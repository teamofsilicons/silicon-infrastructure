//! A very small backend that follows POD-STANDARD.md. It exists only to test the infrastructure.
//!
//!   server serve      the web server
//!   server migrate    changes the database, once before an update
//!   server move-data FILE   takes over the old server's visits, one time in each line
//!   server worker     a second program that runs all the time
//!   server render     a worker that the server calls (stands for a converter)
//!   server cleanup    a timed job
//!   server connect HOST:PORT    can this pod open a connection? (for the tests, because the image has no shell)
//!   server connect https://...  the same with a whole request. It trusts only the certificates in /certificates/rds.pem
use axum::{
    extract::{MatchedPath, Query, Request, State},
    http::StatusCode,
    middleware::Next,
    response::Response,
    routing::{get, post},
    Json, Router,
};
use serde_json::{json, Value};
use sqlx::{postgres::PgPoolOptions, PgPool};
use std::{
    collections::{BTreeMap, HashMap},
    env,
    fs,
    future::Future,
    process::exit,
    process::Command,
    sync::{Arc, Mutex, OnceLock, atomic::{AtomicBool, AtomicU64, Ordering}},
    time::{Duration, Instant},
};
use tokio::{
    net::{TcpListener, TcpStream},
    signal::unix::{signal, SignalKind},
    time::{sleep, timeout},
};

type Failure = Box<dyn std::error::Error + Send + Sync>;

struct App {
    stopping: AtomicBool,
    database: PgPool,
}

fn log(text: &str) {
    println!("{}", json!({ "pod": pod(), "message": text }));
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

/// At most 5 connections per copy. It connects when it is first used, so a copy also starts while the database is away.
fn database(name: &str) -> PgPool {
    let options = PgPoolOptions::new()
        .max_connections(5)
        .acquire_timeout(Duration::from_secs(3));
    options
        .connect_lazy(&setting(name))
        .unwrap_or_else(|problem| {
            log(&format!("{name} is not usable: {problem}"));
            exit(2)
        })
}

fn pod() -> String {
    env::var("POD_NAME").unwrap_or_default()
}

async fn ready(State(app): State<Arc<App>>) -> (StatusCode, &'static str) {
    if app.stopping.load(Ordering::Relaxed) {
        return (StatusCode::SERVICE_UNAVAILABLE, "stopping");
    }
    if broken("ready") {
        return (StatusCode::SERVICE_UNAVAILABLE, "broken on purpose");
    }
    match timeout(
        Duration::from_secs(2),
        sqlx::query("SELECT id FROM visits LIMIT 1").fetch_optional(&app.database),
    )
    .await
    {
        Ok(Ok(_)) => (StatusCode::OK, "ready"),
        _ => (
            StatusCode::SERVICE_UNAVAILABLE,
            "the database does not answer",
        ),
    }
}

async fn home() -> (StatusCode, Json<Value>) {
    let status = if broken("errors") {
        StatusCode::INTERNAL_SERVER_ERROR
    } else {
        StatusCode::OK
    };
    (
        status,
        Json(json!({ "pod": pod(), "greeting": env::var("SAMPLE_GREETING").unwrap_or_default() })),
    )
}

static STARTED: OnceLock<Instant> = OnceLock::new();
static REQUESTS_TOTAL: AtomicU64 = AtomicU64::new(0);
static REQUESTS_BY_ENDPOINT: OnceLock<Mutex<BTreeMap<String, u64>>> = OnceLock::new();

async fn count_requests(request: Request, next: Next) -> Response {
    STARTED.get_or_init(Instant::now);
    let endpoint = request
        .extensions()
        .get::<MatchedPath>()
        .map(|matched| matched.as_str().to_owned())
        .unwrap_or_else(|| "<unmatched>".to_owned());
    if !matches!(endpoint.as_str(), "/health" | "/healthz" | "/readyz") {
        REQUESTS_TOTAL.fetch_add(1, Ordering::Relaxed);
        if let Ok(mut by_endpoint) = REQUESTS_BY_ENDPOINT
            .get_or_init(|| Mutex::new(BTreeMap::new()))
            .lock()
        {
            *by_endpoint.entry(endpoint).or_default() += 1;
        }
    }
    next.run(request).await
}

async fn health() -> Json<Value> {
    let by_endpoint = REQUESTS_BY_ENDPOINT
        .get_or_init(|| Mutex::new(BTreeMap::new()))
        .lock()
        .map(|values| values.clone())
        .unwrap_or_default();
    let memory_used = fs::read_to_string("/proc/self/status").ok().and_then(|status| {
        status.lines().find_map(|line| {
            line.strip_prefix("VmRSS:")?.split_whitespace().next()?.parse::<u64>().ok().map(|kb| kb * 1024)
        })
    });
    let memory_total = fs::read_to_string("/proc/meminfo").ok().and_then(|info| {
        info.lines().find_map(|line| {
            line.strip_prefix("MemTotal:")?.split_whitespace().next()?.parse::<u64>().ok().map(|kb| kb * 1024)
        })
    });
    let (storage_used, storage_total) = match Command::new("df").args(["-kP", "/"]).output() {
        Ok(output) => match String::from_utf8_lossy(&output.stdout).lines().nth(1) {
            Some(line) => {
                let mut fields = line.split_whitespace();
                let total = fields.nth(1).and_then(|value| value.parse::<u64>().ok()).map(|kb| kb * 1024);
                let used = fields.next().and_then(|value| value.parse::<u64>().ok()).map(|kb| kb * 1024);
                (used, total)
            }
            None => (None, None),
        },
        Err(_) => (None, None),
    };
    Json(json!({
        "status": "ok", "service": "silicon-infrastructure-sample",
        "uptime_seconds": STARTED.get_or_init(Instant::now).elapsed().as_secs(),
        "memory": {"used_bytes": memory_used, "total_bytes": memory_total},
        "storage": {"used_bytes": storage_used, "total_bytes": storage_total},
        "requests_total": REQUESTS_TOTAL.load(Ordering::Relaxed),
        "requests_by_endpoint": by_endpoint,
        "process": {"pid": std::process::id()}
    }))
}

async fn visit(State(app): State<Arc<App>>) -> Result<Json<Value>, StatusCode> {
    match sqlx::query_scalar::<_, i64>("INSERT INTO visits DEFAULT VALUES RETURNING id")
        .fetch_one(&app.database)
        .await
    {
        Ok(id) => Ok(Json(json!({ "id": id }))),
        Err(problem) => {
            log(&format!("saving failed: {problem}"));
            Err(StatusCode::INTERNAL_SERVER_ERROR)
        }
    }
}

fn milliseconds(query: &HashMap<String, String>, otherwise: u64) -> Duration {
    Duration::from_millis(
        query
            .get("ms")
            .and_then(|ms| ms.parse().ok())
            .unwrap_or(otherwise)
            .min(60_000),
    )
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
    let status = tokio::fs::read_to_string("/proc/self/status")
        .await
        .unwrap_or_default();
    let line = |name: &str| {
        status
            .lines()
            .find_map(|line| line.strip_prefix(name))
            .unwrap_or("")
            .trim()
            .replace('\t', " ")
    };
    let write = |path: &'static str| async move {
        tokio::fs::write(path, "x")
            .await
            .map_or_else(|problem| problem.to_string(), |_| "written".into())
    };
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
async fn listen(
    app: Arc<App>,
    router: Router<Arc<App>>,
    also: impl Future<Output = ()> + Send + 'static,
) -> Result<(), Failure> {
    let router = router
        .route("/health", get(health))
        .route("/healthz", get(|| async { "ok" }))
        .route("/readyz", get(ready))
        .layer(axum::middleware::from_fn(count_requests))
        .with_state(app.clone());
    let listener = TcpListener::bind("0.0.0.0:8080").await?;
    log("started");
    let (told, stop) = tokio::sync::oneshot::channel::<()>();
    let side = tokio::spawn(also);
    let server = tokio::spawn(async move {
        axum::serve(listener, router)
            .with_graceful_shutdown(async {
                let _ = stop.await;
            })
            .await
    });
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
    let database = database("SAMPLE_MIGRATOR_DATABASE_URL");
    if broken("migrate") {
        return Err("broken on purpose".into());
    }
    sqlx::raw_sql(
        "CREATE TABLE IF NOT EXISTS visits (id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now());
         CREATE TABLE IF NOT EXISTS beats (at timestamptz NOT NULL DEFAULT now(), pod text NOT NULL);
         CREATE TABLE IF NOT EXISTS migrations (at timestamptz NOT NULL DEFAULT now(), pod text NOT NULL);",
    ).execute(&database).await?;
    sqlx::query("INSERT INTO migrations (pod) VALUES ($1)")
        .bind(pod())
        .execute(&database)
        .await?;
    log("the database is up to date");
    Ok(())
}

async fn move_data(file: &str) -> Result<(), Failure> {
    let lines: Vec<String> = std::fs::read_to_string(file)?.lines().map(String::from).collect();
    let mut change = database("DATABASE_URL").begin().await?;
    for line in &lines {
        sqlx::query("INSERT INTO visits (at) VALUES ($1::timestamptz)").bind(line).execute(&mut *change).await?;
    }
    change.commit().await?;
    log(&format!("moved {} visits", lines.len()));
    Ok(())
}

async fn cleanup() -> Result<(), Failure> {
    let gone = sqlx::query("DELETE FROM beats WHERE at < now() - interval '1 day'")
        .execute(&database("DATABASE_URL"))
        .await?
        .rows_affected();
    log(&format!("removed {gone} old lines"));
    Ok(())
}

async fn try_connection(address: &str) -> Result<(), Failure> {
    timeout(Duration::from_secs(4), TcpStream::connect(address))
        .await
        .map_err(|_| "no answer within 4 seconds")??;
    println!("connected to {address}");
    Ok(())
}

fn try_request(url: &str) -> Result<(), Failure> {
    use ureq::tls::{parse_pem, PemItem, RootCerts, TlsConfig};
    let file = std::fs::read("/certificates/rds.pem")?;
    let trusted: Vec<_> = parse_pem(&file)
        .filter_map(|item| match item {
            Ok(PemItem::Certificate(certificate)) => Some(certificate),
            _ => None,
        })
        .collect();
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .timeout_global(Some(Duration::from_secs(5)))
        .tls_config(
            TlsConfig::builder()
                .root_certs(RootCerts::new_with_certs(&trusted))
                .build(),
        )
        .build()
        .into();
    println!("{}", agent.get(url).call()?.body_mut().read_to_string()?);
    Ok(())
}

#[tokio::main]
async fn main() {
    let app = || {
        Arc::new(App {
            stopping: AtomicBool::new(false),
            database: database("DATABASE_URL"),
        })
    };
    let words: Vec<String> = env::args().skip(1).collect();
    let result = match words.first().map(String::as_str) {
        Some("serve") => {
            setting("SAMPLE_GREETING");
            let router = Router::new()
                .route("/", get(home))
                .route("/visits", post(visit))
                .route("/slow", get(slow))
                .route("/burn", get(burn))
                .route("/whoami", get(whoami));
            listen(app(), router, async {
                if broken("crash") {
                    sleep(Duration::from_secs(60)).await;
                    log("crashing on purpose");
                    exit(1);
                }
            })
            .await
        }
        Some("worker") => {
            let app = app();
            let beating = app.clone();
            listen(app, Router::new(), async move {
                loop {
                    let _ = sqlx::query("INSERT INTO beats (pod) VALUES ($1)")
                        .bind(pod())
                        .execute(&beating.database)
                        .await;
                    sleep(Duration::from_secs(1)).await;
                }
            })
            .await
        }
        Some("render") => {
            // It has no secrets and no way out, so /readyz of the server (which asks the database) is not for it.
            let router = Router::new()
                .route("/healthz", get(|| async { "ok" }))
                .route("/readyz", get(|| async { "ready" }))
                .route("/render", get(slow))
                .route("/whoami", get(whoami));
            let listener = TcpListener::bind("0.0.0.0:8080").await.expect("port 8080");
            axum::serve(listener, router)
                .with_graceful_shutdown(terminated())
                .await
                .map_err(Into::into)
        }
        Some("migrate") => migrate().await,
        Some("cleanup") => cleanup().await,
        Some("move-data") if words.len() == 2 => move_data(&words[1]).await,
        Some("connect") if words.len() == 2 && words[1].starts_with("https://") => {
            try_request(&words[1])
        }
        Some("connect") if words.len() == 2 => try_connection(&words[1]).await,
        _ => Err(
            "use: server serve | migrate | move-data FILE | worker | render | cleanup | connect HOST:PORT".into(),
        ),
    };
    if let Err(problem) = result {
        log(&format!("failed: {problem}"));
        exit(1);
    }
}
