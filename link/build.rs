//! Gives the Windows program its icon.

fn main() {
    println!("cargo::rerun-if-changed=assets/icon.ico");
    #[cfg(windows)]
    if std::env::var_os("CARGO_CFG_WINDOWS").is_some() {
        winresource::WindowsResource::new()
            .set_icon("assets/icon.ico")
            .set("ProductName", "Motion Studio Link")
            .set("FileDescription", "Motion Studio Link")
            .compile()
            .expect("the icon can be built in");
    }
}
