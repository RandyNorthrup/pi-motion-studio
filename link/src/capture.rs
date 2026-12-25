//! Listens to the sound of this computer.
//!
//! Windows and macOS let an app record what a device plays. On Linux the sound
//! server does that, and its own small programs `parec` or `pw-record` read it.

use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender};
use std::thread;
use std::time::Duration;

use crate::net::Event;

/// How often to look whether the sound now goes to another device.
const LOOK: Duration = Duration::from_secs(2);

pub enum Order {
    /// Listen to a device, or to all that the computer plays.
    Start(Option<String>),
    Stop,
}

/// Obeys orders on a thread of its own, and sends sound to `out`.
pub fn run(orders: Receiver<Order>, out: Sender<Event>) {
    thread::spawn(move || {
        let mut wanted: Option<Option<String>> = None;
        let mut open: Option<system::Open> = None;
        loop {
            match orders.recv_timeout(LOOK) {
                Ok(Order::Start(source)) => {
                    if wanted.as_ref() != Some(&source) {
                        open = None;
                    }
                    wanted = Some(source);
                }
                Ok(Order::Stop) => {
                    wanted = None;
                    open = None;
                }
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => return,
            }
            let Some(source) = &wanted else { continue };
            if open.as_mut().is_some_and(|open| !open.good()) {
                open = None;
            }
            if open.is_none() {
                match system::open(source.as_deref(), &out) {
                    Ok(fresh) => {
                        open = Some(fresh);
                        let _ = out.send(Event::Problem(None));
                    }
                    Err(error) => {
                        let _ = out.send(Event::Problem(Some(error)));
                    }
                }
            }
        }
    });
}

pub use system::devices;

#[cfg(any(windows, target_os = "macos"))]
mod system {
    use std::sync::Arc;
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::mpsc::Sender;

    use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
    use cpal::{Device, ErrorKind, FromSample, SampleFormat, SizedSample};

    use crate::convert::Converter;
    use crate::net::Event;

    pub struct Open {
        _stream: cpal::Stream,
        broken: Arc<AtomicBool>,
        /// Set if the stream belongs to the usual device, which can become another one.
        usual: Option<cpal::DeviceId>,
    }

    impl Open {
        pub fn good(&mut self) -> bool {
            let same = || self.usual.is_none() || cpal::default_host().default_output_device().and_then(|device| device.id().ok()) == self.usual;
            !self.broken.load(Ordering::Relaxed) && same()
        }
    }

    fn name(device: &Device) -> Option<String> {
        Some(device.description().ok()?.name().to_owned())
    }

    /// The names of all inputs, such as an audio interface or a mixer.
    pub fn devices() -> Vec<String> {
        let mut names: Vec<String> = cpal::default_host().input_devices().map(|all| all.filter_map(|device| name(&device)).collect()).unwrap_or_default();
        names.sort();
        names.dedup();
        names
    }

    pub fn open(source: Option<&str>, out: &Sender<Event>) -> Result<Open, String> {
        let host = cpal::default_host();
        let (device, usual) = match source {
            Some(wanted) => {
                let device = host.input_devices().ok().and_then(|mut all| all.find(|device| name(device).as_deref() == Some(wanted)));
                (device.ok_or_else(|| format!("{wanted} is not connected."))?, None)
            }
            None => {
                let device = host.default_output_device().ok_or("This computer has no sound output.")?;
                let id = device.id().ok();
                (device, id)
            }
        };
        let config = if source.is_some() { device.default_input_config() } else { device.default_output_config() };
        let config = config.map_err(|error| error.to_string())?;
        let broken = Arc::new(AtomicBool::new(false));
        let stream = match config.sample_format() {
            SampleFormat::F32 => build::<f32>(&device, config.into(), out, &broken),
            SampleFormat::I16 => build::<i16>(&device, config.into(), out, &broken),
            SampleFormat::I32 => build::<i32>(&device, config.into(), out, &broken),
            SampleFormat::I24 => build::<cpal::I24>(&device, config.into(), out, &broken),
            other => return Err(format!("The sound format {other} is unknown.")),
        }
        .and_then(|stream| stream.play().map(|()| stream))
        .map_err(|error| match error.kind() {
            ErrorKind::PermissionDenied => "This app may not listen yet. Allow it in the privacy settings of the computer.".to_owned(),
            _ => error.to_string(),
        })?;
        Ok(Open { _stream: stream, broken, usual })
    }

    fn build<T: SizedSample>(device: &Device, config: cpal::StreamConfig, out: &Sender<Event>, broken: &Arc<AtomicBool>) -> Result<cpal::Stream, cpal::Error>
    where
        f32: FromSample<T>,
    {
        let (mut converter, mut samples) = (Converter::new(config.channels, config.sample_rate), Vec::new());
        let (out, broken) = (out.clone(), Arc::clone(broken));
        device.build_input_stream(
            config,
            move |data: &[T], _: &_| {
                samples.clear();
                samples.extend(data.iter().map(|&sample| sample.to_sample::<f32>()));
                let mut frames = Vec::with_capacity(data.len());
                converter.push(&samples, &mut frames);
                let _ = out.send(Event::Sound(frames));
            },
            move |error| {
                if !matches!(error.kind(), ErrorKind::Xrun | ErrorKind::RealtimeDenied) {
                    broken.store(true, Ordering::Relaxed);
                }
            },
            None,
        )
    }
}

#[cfg(not(any(windows, target_os = "macos")))]
mod system {
    use std::io::Read;
    use std::process::{Child, Command, Stdio};
    use std::sync::mpsc::Sender;
    use std::thread;

    use crate::net::Event;
    use crate::wire::RATE;

    pub struct Open(Child);

    impl Open {
        pub fn good(&mut self) -> bool {
            matches!(self.0.try_wait(), Ok(None))
        }
    }

    impl Drop for Open {
        fn drop(&mut self) {
            let _ = self.0.kill();
            let _ = self.0.wait();
        }
    }

    /// The names of all inputs, such as an audio interface or a mixer.
    pub fn devices() -> Vec<String> {
        let Ok(answer) = Command::new("pactl").args(["list", "short", "sources"]).output() else { return Vec::new() };
        let names = String::from_utf8_lossy(&answer.stdout).lines().filter_map(|line| line.split('\t').nth(1).map(str::to_owned)).collect::<Vec<_>>();
        names.into_iter().filter(|name| !name.ends_with(".monitor")).collect()
    }

    fn reader(program: &str, source: Option<&str>) -> Command {
        let mut command = Command::new(program);
        if program == "parec" {
            command.args([format!("--device={}", source.unwrap_or("@DEFAULT_MONITOR@")), format!("--rate={RATE}")]);
            command.args(["--format=s16le", "--channels=2", "--latency-msec=10", "--client-name=Motion Studio Link"]);
        } else {
            command.args(["--raw", "--format=s16", "--channels=2", "--latency=10ms"]).arg(format!("--rate={RATE}"));
            match source {
                Some(name) => command.args(["--target", name]),
                None => command.args(["-P", "{ stream.capture.sink=true }"]),
            };
            command.arg("-");
        }
        command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
        command
    }

    pub fn open(source: Option<&str>, out: &Sender<Event>) -> Result<Open, String> {
        let mut child = ["parec", "pw-record"]
            .iter()
            .find_map(|program| reader(program, source).spawn().ok())
            .ok_or("Install the package pulseaudio-utils, or pipewire-bin.")?;
        let (mut sound, out) = (child.stdout.take().ok_or("The sound server does not answer.")?, out.clone());
        thread::spawn(move || {
            let (mut bytes, mut kept) = ([0u8; 4096], 0);
            while let Ok(count @ 1..) = sound.read(&mut bytes[kept..]) {
                let (whole, rest) = bytes[..kept + count].as_chunks::<4>();
                let frames = whole.iter().map(|&[a, b, c, d]| [i16::from_le_bytes([a, b]), i16::from_le_bytes([c, d])]).collect();
                let (start, left) = (kept + count - rest.len(), rest.len());
                if out.send(Event::Sound(frames)).is_err() {
                    return;
                }
                bytes.copy_within(start..start + left, 0);
                kept = left;
            }
        });
        Ok(Open(child))
    }
}
