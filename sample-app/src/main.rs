//! A very small backend that follows POD-STANDARD.md. It exists only to test the infrastructure.
//!
//!   server serve      the web server
//!   server migrate    changes the database, once before an update
//!   server worker     a second program that runs all the time
//!   server render     a worker that the server calls (stands for a converter)
//!   server cleanup    a timed job
//!   server connect HOST:PORT    can this pod open a connection? (for the tests, because the image has no shell)
use axum::{extract::{Query, State}, http::StatusCode, routing::{get, post}, Json, Router};
use serde_json::{json, Value};
use std::{collections::HashMap, env, future::Future, process::exit, sync::atomic::{AtomicBool, Ordering}, sync::Arc, time::{Duration, Instant}};
use tokio::{net::{TcpListener, TcpStream}, signal::unix::{signal, SignalKind}, sync::Mutex, time::{sleep, timeout}};
use tokio_postgres::{Client, NoTls};

type Failure = Box<dyn std::error::Error + Send + Sync>;

struct App {
    stopping: AtomicBool,
    database: Mutex<Option<Arc<Client>>>, // one connection per copy, opened again when it breaks
}

fn log(text: &str) {
    println!("{}", json!({ "pod": env::var("POD_NAME").unwrap_or_default(), "message": text }));
}

fn setting(name: &str) -> String {
    env::var(name).unwrap_or_else(|_| {
        log(&format!("the setting {name} is missing"));
        exit(2)
    })
}

/// For the tests: a version that is broken on purpose.
fn broken(what: &str) -> bool {
    env::var("SAMPLE_BREAK").is_ok_and(|value| value == what)
}

async fn connect(name: &str) -> Result<Client, Failure> {
    let (client, connection) = timeout(Duration::from_secs(3), tokio_postgres::connect(&setting(name), NoTls)).await??;
    tokio::spawn(connection);
    Ok(client)
}

impl App {
    async fn client(&self) -> Result<Arc<Client>, Failure> {
        let mut slot = self.database.lock().await;
        if let Some(client) = slot.as_ref().filter(|client| !client.is_closed()) {
            return Ok(client.clone());
        }
        let client = Arc::new(connect("DATABASE_URL").await?);
        *slot = Some(client.clone());
        Ok(client)
    }
}

async fn ready(State(app): State<Arc<App>>) -> (StatusCode, &'static str) {
    if app.stopping.load(Ordering::Relaxed) {
        return (StatusCode::SERVICE_UNAVAILABLE, "stopping");
    }
    if broken("ready") {
        return (StatusCode::SERVICE_UNAVAILABLE, "broken on purpose");
    }
    let check = async { Ok::<_, Failure>(app.client().await?.query_one("SELECT count(*) FROM visits", &[]).await?) };
    match timeout(Duration::from_secs(2), check).await {
        Ok(Ok(_)) => (StatusCode::OK, "ready"),
        _ => (StatusCode::SERVICE_UNAVAILABLE, "the database does not answer"),
    }
}

async fn home() -> (StatusCode, Json<Value>) {
    let status = if broken("errors") { StatusCode::INTERNAL_SERVER_ERROR } else { StatusCode::OK };
    (status, Json(json!({ "pod": env::var("POD_NAME").unwrap_or_default(), "greeting": env::var("SAMPLE_GREETING").unwrap_or_default() })))
}

async fn visit(State(app): State<Arc<App>>) -> Result<Json<Value>, StatusCode> {
    let write = async { Ok::<_, Failure>(app.client().await?.query_one("INSERT INTO visits DEFAULT VALUES RETURNING id", &[]).await?) };
    match write.await {
        Ok(row) => Ok(Json(json!({ "id": row.get::<_, i64>(0) }))),
        Err(problem) => {
            log(&format!("saving failed: {problem}"));
            Err(StatusCode::INTERNAL_SERVER_ERROR)
        }
    }
}

fn milliseconds(query: &HashMap<String, String>, otherwise: u64) -> Duration {
    Duration::from_millis(query.get("ms").and_then(|ms| ms.parse().ok()).unwrap_or(otherwise).min(60_000))
}

/// Waits, like a request that asks somebody else.
async fn slow(Query(query): Query<HashMap<String, String>>) -> &'static str {
    sleep(milliseconds(&query, 2000)).await;
    "done"
}

/// Uses the processor, so that more copies are needed.
async fn burn(Query(query): Query<HashMap<String, String>>) -> String {
    let (end, mut number) = (Instant::now() + milliseconds(&query, 20), 1u64);
    while Instant::now() < end {
        for _ in 0..1000 {
            number = number.wrapping_mul(6364136223846793005).wrapping_add(1);
        }
    }
    number.to_string()
}

/// What this copy is allowed to do, as seen from inside.
async fn whoami() -> Json<Value> {
    let status = tokio::fs::read_to_string("/proc/self/status").await.unwrap_or_default();
    let line = |name: &str| status.lines().find_map(|line| line.strip_prefix(name)).unwrap_or("").trim().replace('\t', " ");
    let write = |path: &'static str| async move { tokio::fs::write(path, "x").await.map_or_else(|problem| problem.to_string(), |_| "written".into()) };
    let mut names: Vec<String> = env::vars().map(|(name, _)| name).collect();
    names.sort();
    Json(json!({
        "user": line("Uid:"), "group": line("Gid:"), "rights": line("CapEff:"), "no_new_rights": line("NoNewPrivs:"), "seccomp": line("Seccomp:"),
        "write_/file": write("/file").await, "write_/tmp/file": write("/tmp/file").await,
        "service_account_token": tokio::fs::metadata("/var/run/secrets/kubernetes.io/serviceaccount/token").await.is_ok(),
        "setting_names": names,
    }))
}

async fn terminated() {
    let mut term = signal(SignalKind::terminate()).expect("signal");
    let mut interrupt = signal(SignalKind::interrupt()).expect("signal");
    tokio::select! { _ = term.recv() => {}, _ = interrupt.recv() => {} }
}

/// Runs until SIGTERM, then finishes the running requests, 25 seconds at most.
async fn listen(app: Arc<App>, router: Router<Arc<App>>, also: impl Future<Output = ()> + Send + 'static) -> Result<(), Failure> {
    let router = router.route("/healthz", get(|| async { "ok" })).route("/readyz", get(ready)).with_state(app.clone());
    let listener = TcpListener::bind("0.0.0.0:8080").await?;
    log("started");
    let (told, stop) = tokio::sync::oneshot::channel::<()>();
    let side = tokio::spawn(also);
    let server = tokio::spawn(async move { axum::serve(listener, router).with_graceful_shutdown(async { let _ = stop.await; }).await });
    terminated().await;
    app.stopping.store(true, Ordering::Relaxed);
    side.abort();
    log("SIGTERM: finishing the running requests");
    let _ = told.send(());
    match timeout(Duration::from_secs(25), server).await {
        Ok(_) => log("stopped, nothing left to do"),
        Err(_) => log("stopped, some requests took too long"),
    }
    Ok(())
}

async fn migrate() -> Result<(), Failure> {
    let client = connect("SAMPLE_MIGRATOR_DATABASE_URL").await?;
    if broken("migrate") {
        return Err("broken on purpose".into());
    }
    client.batch_execute(
        "CREATE TABLE IF NOT EXISTS visits (id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now());
         CREATE TABLE IF NOT EXISTS beats (at timestamptz NOT NULL DEFAULT now(), pod text NOT NULL);
         CREATE TABLE IF NOT EXISTS migrations (at timestamptz NOT NULL DEFAULT now(), pod text NOT NULL);",
    ).await?;
    client.execute("INSERT INTO migrations (pod) VALUES ($1)", &[&env::var("POD_NAME").unwrap_or_default()]).await?;
    log("the database is up to date");
    Ok(())
}

async fn cleanup() -> Result<(), Failure> {
    let gone = connect("DATABASE_URL").await?.execute("DELETE FROM beats WHERE at < now() - interval '1 day'", &[]).await?;
    log(&format!("removed {gone} old lines"));
    Ok(())
}

async fn try_connection(address: &str) -> Result<(), Failure> {
    timeout(Duration::from_secs(4), TcpStream::connect(address)).await.map_err(|_| "no answer within 4 seconds")??;
    println!("connected to {address}");
    Ok(())
}

#[tokio::main]
async fn main() {
    let app = Arc::new(App { stopping: AtomicBool::new(false), database: Mutex::new(None) });
    let words: Vec<String> = env::args().skip(1).collect();
    let result = match words.first().map(String::as_str) {
        Some("serve") => {
            setting("SAMPLE_GREETING");
            let router = Router::new().route("/", get(home)).route("/visits", post(visit)).route("/slow", get(slow))
                .route("/burn", get(burn)).route("/whoami", get(whoami));
            listen(app, router, async {
                if broken("crash") {
                    sleep(Duration::from_secs(60)).await;
                    log("crashing on purpose");
                    exit(1);
                }
            }).await
        }
        Some("worker") => {
            let beating = app.clone();
            listen(app, Router::new(), async move {
                loop {
                    if let Ok(client) = beating.client().await {
                        let _ = client.execute("INSERT INTO beats (pod) VALUES ($1)", &[&env::var("POD_NAME").unwrap_or_default()]).await;
                    }
                    sleep(Duration::from_secs(1)).await;
                }
            }).await
        }
        Some("render") => {
            // It has no secrets and no way out, so /readyz of the server (which asks the database) is not for it.
            let router = Router::new().route("/healthz", get(|| async { "ok" })).route("/readyz", get(|| async { "ready" })).route("/render", get(slow)).route("/whoami", get(whoami));
            let listener = TcpListener::bind("0.0.0.0:8080").await.expect("port 8080");
            axum::serve(listener, router).with_graceful_shutdown(terminated()).await.map_err(Into::into)
        }
        Some("migrate") => migrate().await,
        Some("cleanup") => cleanup().await,
        Some("connect") if words.len() == 2 => try_connection(&words[1]).await,
        _ => Err("use: server serve | migrate | worker | render | cleanup | connect HOST:PORT".into()),
    };
    if let Err(problem) = result {
        log(&format!("failed: {problem}"));
        exit(1);
    }
}
