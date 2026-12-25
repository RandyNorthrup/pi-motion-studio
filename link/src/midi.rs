//! Listens to one MIDI input for its clock, 24 ticks for each beat, and counts them.

use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender};
use std::thread;
use std::time::{Duration, Instant};

use midir::{Ignore, MidiInput, MidiInputConnection};

use crate::net::Event;

const NAME: &str = "Motion Studio Link";
const LOOK: Duration = Duration::from_secs(3);

/// One tick, and what is known about the place in the song.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Tick {
    /// Microseconds since some moment.
    pub stamp: u64,
    /// Ticks since the beginning of the song.
    pub number: u32,
    /// Whether the beginning is known, or the counting has just begun somewhere.
    pub placed: bool,
    pub playing: bool,
}

struct Counter {
    started: Instant,
    number: u32,
    placed: bool,
    playing: bool,
}

impl Counter {
    fn new() -> Self {
        Self { started: Instant::now(), number: 0, placed: false, playing: true }
    }

    /// Whatever else there is, such as notes, does not matter.
    fn read(&mut self, message: &[u8]) -> Option<Tick> {
        match *message {
            [0xf8, ..] => {
                let stamp = u64::try_from(self.started.elapsed().as_micros()).unwrap_or(0);
                let tick = Tick { stamp, number: self.number, placed: self.placed, playing: self.playing };
                self.number = self.number.wrapping_add(1);
                return Some(tick);
            }
            [0xfa, ..] => (self.number, self.placed, self.playing) = (0, true, true),
            [0xfb, ..] => self.playing = true,
            [0xfc, ..] => self.playing = false,
            // The place in sixteenths, each of them 6 ticks.
            [0xf2, low, high, ..] => (self.number, self.placed) = ((u32::from(low & 127) | u32::from(high & 127) << 7) * 6, true),
            _ => {}
        }
        None
    }
}

/// Linux adds numbers to the names that change each time.
fn plain(name: &str) -> &str {
    match name.rsplit_once(' ') {
        Some((front, end)) if end.contains(':') && end.chars().all(|c| c.is_ascii_digit() || c == ':') => front,
        _ => name,
    }
}

fn input() -> Option<MidiInput> {
    let mut input = MidiInput::new(NAME).ok()?;
    input.ignore(Ignore::None); // the clock is what others leave out
    Some(input)
}

/// The names of all MIDI inputs.
pub fn ports() -> Vec<String> {
    let Some(input) = input() else { return Vec::new() };
    let mut names: Vec<_> = input.ports().iter().filter_map(|port| input.port_name(port).ok()).map(|name| plain(&name).to_owned()).collect();
    names.sort();
    names.dedup();
    names
}

fn open(wanted: &str, events: &Sender<Event>) -> Result<MidiInputConnection<Counter>, String> {
    let input = input().ok_or("This computer has no MIDI.")?;
    let port = input.ports().into_iter().find(|port| input.port_name(port).is_ok_and(|name| plain(&name) == wanted));
    let port = port.ok_or_else(|| format!("{wanted} is not there."))?;
    let events = events.clone();
    let hear = move |_, message: &[u8], counter: &mut Counter| {
        if let Some(tick) = counter.read(message) {
            let _ = events.send(Event::Tick(tick));
        }
    };
    input.connect(&port, NAME, hear, Counter::new()).map_err(|_| format!("Another program uses {wanted}. On Windows only one can have it."))
}

/// Keeps the chosen input open, also after it has been unplugged for a while.
pub fn run(orders: Receiver<Option<String>>, events: Sender<Event>) {
    thread::spawn(move || {
        let (mut wanted, mut connection): (Option<String>, Option<MidiInputConnection<Counter>>) = (None, None);
        loop {
            match orders.recv_timeout(if wanted.is_some() { LOOK } else { Duration::from_secs(3600) }) {
                Ok(name) => {
                    connection = None; // it has to be closed before it can be opened again
                    wanted = name;
                }
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => return,
            }
            let problem = match &wanted {
                None => None,
                Some(name) if connection.is_some() && ports().contains(name) => None,
                Some(name) => {
                    connection = None;
                    match open(name, &events) {
                        Ok(fresh) => {
                            connection = Some(fresh);
                            None
                        }
                        Err(problem) => Some(problem),
                    }
                }
            };
            if events.send(Event::MidiProblem(problem)).is_err() {
                return;
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    fn numbers(counter: &mut Counter, count: usize) -> Vec<u32> {
        (0..count).filter_map(|_| counter.read(&[0xf8])).map(|tick| tick.number).collect()
    }

    #[test]
    fn ticks_are_counted_from_the_start_or_from_a_place() {
        let mut counter = Counter::new();
        assert_eq!(numbers(&mut counter, 3), [0, 1, 2]);
        assert!(!counter.read(&[0xf8]).expect("a tick").placed);
        assert_eq!(counter.read(&[0xfa]), None);
        assert_eq!(numbers(&mut counter, 2), [0, 1]);
        assert_eq!(counter.read(&[0xfc]), None);
        let tick = counter.read(&[0xf8]).expect("a tick");
        assert!(tick.placed && !tick.playing);
        counter.read(&[0xf2, 6, 1]);
        counter.read(&[0xfb]);
        assert_eq!(numbers(&mut counter, 1), [134 * 6]);
    }

    #[test]
    fn everything_else_is_left_alone() {
        let mut counter = Counter::new();
        for message in [&[][..], &[0x90, 60, 100], &[0xf2], &[0xf2, 1], &[0xfe], &[0xf0, 1, 2, 0xf7]] {
            assert_eq!(counter.read(message), None);
        }
        assert_eq!(numbers(&mut counter, 1), [0]);
    }

    #[test]
    fn names_stay_the_same() {
        assert_eq!(plain("USB MIDI:USB MIDI 1 24:0"), "USB MIDI:USB MIDI 1");
        assert_eq!(plain("DDJ-400 MIDI 1"), "DDJ-400 MIDI 1");
        assert_eq!(plain("loopMIDI"), "loopMIDI");
    }
}
