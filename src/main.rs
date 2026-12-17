#[tokio::main]
async fn main() -> anyhow::Result<()> {
    ticket_bot::init_runtime();
    let _ = rustls::crypto::aws_lc_rs::default_provider().install_default();
    ticket_bot::app::run().await
}
