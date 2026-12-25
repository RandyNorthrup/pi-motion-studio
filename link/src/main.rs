//! Motion Studio Link: sends the sound of this computer to a Motion Studio in the network.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod app;
mod capture;
#[cfg(any(windows, target_os = "macos", test))]
mod convert;
mod midi;
mod net;
mod settings;
mod wire;

use std::sync::mpsc::channel;
use std::sync::{Arc, Mutex, PoisonError};
use std::thread;
use std::time::Duration;

use net::{Net, Phase, View};

const HELP: &str = "Motion Studio Link sends the sound of this computer to a Motion Studio in the network.

Usage: motion-studio-link [--no-window]

  --no-window   connect to the first studio that is found, and print what happens";

/// The name under which the studio shows this computer.
fn title() -> String {
    let from = |name| std::env::var(name).ok().filter(|text: &String| !text.trim().is_empty());
    from("COMPUTERNAME")
        .or_else(|| from("HOSTNAME"))
        .or_else(|| std::fs::read_to_string("/etc/hostname").ok())
        .or_else(|| String::from_utf8(std::process::Command::new("hostname").output().ok()?.stdout).ok())
        .map_or_else(|| "Computer".to_owned(), |name| name.trim().trim_end_matches(".local").to_owned())
}

fn main() -> eframe::Result {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let window = match arguments.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        [] => true,
        ["--no-window"] => false,
        _ => {
            println!("{HELP}");
            return Ok(());
        }
    };
    let view = Arc::new(Mutex::new(View::default()));
    let (events, inbox) = channel();
    let (capture, orders) = channel();
    capture::run(orders, events.clone());
    let (midi, ports) = channel();
    midi::run(ports, events.clone());
    let net = Net::new(settings::Settings::load(), title(), Arc::clone(&view), capture, midi, &events);
    thread::spawn(move || net.run(&inbox));
    if window {
        return app::run(view, events);
    }
    let mut last = String::new();
    loop {
        thread::sleep(Duration::from_millis(500));
        let now = view.lock().unwrap_or_else(PoisonError::into_inner).clone();
        if let (Phase::Alone, Some((id, _))) = (now.phase, now.studios.first()) {
            let _ = events.send(net::Event::Connect(*id));
        }
        let text = format!("{:?} {} {:?} {}", now.phase, now.name, now.way.map(|(address, _)| address), now.problem.unwrap_or_default());
        if text != last {
            println!("{text}");
            last = text;
        }
    }
}
