FROM rust:1-trixie AS build
WORKDIR /src
COPY . .
RUN cargo build --release --locked -p sample --bin server && install -D target/release/server /out/server

FROM gcr.io/distroless/cc-debian13:nonroot
COPY --from=build /out/server /server
EXPOSE 8080
ENTRYPOINT ["/server"]
