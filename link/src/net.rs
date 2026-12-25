//! Finds studios in every network of this computer, and sends the sound to the one that has been chosen.

use std::collections::HashMap;
use std::io;
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr, SocketAddrV6, UdpSocket};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Mutex, PoisonError};
use std::thread;
use std::time::{Duration, Instant};

use crate::capture::Order;
use crate::midi::Tick;
use crate::settings::Settings;
use crate::wire::{self, FRAMES, Frame, GROUP, Id, PORT, State};

const TICK: Duration = Duration::from_millis(200);
const HELLO: Duration = Duration::from_secs(1);
/// Between two questions into all networks, while there is a connection.
const SEARCH: Duration = Duration::from_secs(5);
/// Without an answer for so long, a way to the studio is closed.
const GONE: Duration = Duration::from_millis(3500);
const FORGOTTEN: Duration = Duration::from_secs(12);
/// The first bit of a stamp tells the answer to a hello from that to a question.
const TO_ME: u64 = 1 << 63;

pub enum Event {
    Message(Vec<u8>, SocketAddr),
    Sound(Vec<Frame>),
    Problem(Option<String>),
    Connect(Id),
    Disconnect,
    Source(Option<String>),
    Midi(Option<String>),
    MidiProblem(Option<String>),
    Tick(Tick),
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Phase {
    #[default]
    Alone,
    Lost,
    Connected(State),
}

/// What the window shows.
#[derive(Clone, Default)]
pub struct View {
    pub phase: Phase,
    /// The chosen studio, and the way to it.
    pub name: String,
    pub way: Option<(IpAddr, f32)>,
    pub studios: Vec<(Id, String)>,
    pub source: Option<String>,
    pub level: f32,
    pub heard: Option<Instant>,
    pub problem: Option<String>,
    /// The chosen MIDI input, when its clock was heard last, and what is wrong with it.
    pub midi: Option<String>,
    pub ticked: Option<Instant>,
    pub midi_problem: Option<String>,
}

struct Way {
    to: SocketAddr,
    /// Milliseconds there and back.
    delay: f32,
    seen: Instant,
}

struct Studio {
    name: String,
    ways: Vec<Way>,
    state: State,
    seen: Instant,
}

impl Studio {
    /// The quickest way, which is the cable if there is one. A little better is not enough to change to it.
    fn best(&mut self, now: Instant) -> Option<&Way> {
        self.ways.retain(|way| now - way.seen < GONE + SEARCH);
        let first = self.ways.first()?;
        // A way that has fallen silent is replaced by any that has not, however slow that one is.
        let enough = if now - first.seen > GONE { f32::INFINITY } else { first.delay * 0.6 };
        let quick = (1..self.ways.len()).filter(|&n| now - self.ways[n].seen <= GONE).min_by(|&a, &b| self.ways[a].delay.total_cmp(&self.ways[b].delay));
        if let Some(quick) = quick.filter(|&n| self.ways[n].delay < enough) {
            self.ways.swap(0, quick);
        }
        self.ways.first()
    }
}

pub struct Net {
    settings: Settings,
    view: Arc<Mutex<View>>,
    capture: Sender<Order>,
    midi: Sender<Option<String>>,
    four: Option<UdpSocket>,
    six: Option<UdpSocket>,
    title: String,
    studios: HashMap<Id, Studio>,
    number: u32,
    started: Instant,
    searched: Option<Instant>,
    greeted: Option<Instant>,
}

impl Net {
    pub fn new(settings: Settings, title: String, view: Arc<Mutex<View>>, capture: Sender<Order>, midi: Sender<Option<String>>, events: &Sender<Event>) -> Self {
        let open = |address: IpAddr| {
            let socket = UdpSocket::bind((address, 0)).ok()?;
            let (ear, events) = (socket.try_clone().ok()?, events.clone());
            thread::spawn(move || {
                let mut message = [0; 1500];
                loop {
                    match ear.recv_from(&mut message) {
                        Ok((count, from)) if events.send(Event::Message(message[..count].to_vec(), from)).is_err() => return,
                        Ok(_) => {}
                        // Windows reports here that nobody listens at some address.
                        Err(error) if matches!(error.kind(), io::ErrorKind::ConnectionReset | io::ErrorKind::ConnectionRefused | io::ErrorKind::Interrupted) => {}
                        Err(_) => thread::sleep(TICK),
                    }
                }
            });
            Some(socket)
        };
        let four = open(Ipv4Addr::UNSPECIFIED.into()).filter(|socket| socket.set_broadcast(true).is_ok());
        let mut number = [0; 4];
        // The studio ignores numbers from the past, so that the app does not begin with the same one each time.
        let _ = getrandom::fill(&mut number);
        {
            let mut view = view.lock().unwrap_or_else(PoisonError::into_inner);
            (view.source, view.midi) = (settings.source.clone(), settings.midi.clone());
        }
        Self {
            settings,
            view,
            capture,
            midi,
            four,
            six: open(Ipv6Addr::UNSPECIFIED.into()),
            title,
            studios: HashMap::new(),
            number: u32::from_be_bytes(number) >> 1,
            started: Instant::now(),
            searched: None,
            greeted: None,
        }
    }

    pub fn run(mut self, events: &Receiver<Event>) {
        if self.settings.studio.is_some() {
            self.listen();
        }
        let _ = self.midi.send(self.settings.midi.clone());
        loop {
            match events.recv_timeout(TICK) {
                Ok(Event::Sound(frames)) => self.sound(&frames),
                Ok(Event::Message(message, from)) => self.message(&message, from),
                Ok(Event::Problem(problem)) => self.show(|view| view.problem = problem),
                Ok(Event::Connect(id)) => {
                    self.settings.studio = Some(id);
                    self.settings.save();
                    self.greeted = None;
                    self.listen();
                }
                Ok(Event::Disconnect) => {
                    self.settings.studio = None;
                    self.settings.save();
                    let _ = self.capture.send(Order::Stop);
                }
                Ok(Event::Source(source)) => {
                    self.settings.source.clone_from(&source);
                    self.settings.save();
                    self.show(|view| (view.source, view.problem) = (source, None));
                    if self.settings.studio.is_some() {
                        self.listen();
                    }
                }
                Ok(Event::Midi(midi)) => {
                    self.settings.midi.clone_from(&midi);
                    self.settings.save();
                    let _ = self.midi.send(midi.clone());
                    self.show(|view| (view.midi, view.ticked, view.midi_problem) = (midi, None, None));
                }
                Ok(Event::MidiProblem(problem)) => self.show(|view| view.midi_problem = problem),
                Ok(Event::Tick(tick)) => self.tick_of_the_clock(tick),
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => return,
            }
            self.tick();
        }
    }

    fn listen(&self) {
        let _ = self.capture.send(Order::Start(self.settings.source.clone()));
    }

    fn show(&self, change: impl FnOnce(&mut View)) {
        change(&mut self.view.lock().unwrap_or_else(PoisonError::into_inner));
    }

    fn stamp(&self) -> u64 {
        u64::try_from(self.started.elapsed().as_micros()).unwrap_or(0)
    }

    fn send(&self, message: &[u8], to: SocketAddr) {
        if let Some(socket) = if to.is_ipv4() { &self.four } else { &self.six } {
            let _ = socket.send_to(message, to); // whatever gets lost here is sent again soon
        }
    }

    /// Ask into every network. Even a bare cable is one, because IPv6 needs no addresses to be set.
    fn search(&self) {
        let question = wire::search(self.stamp());
        for network in if_addrs::get_if_addrs().unwrap_or_default() {
            if network.is_loopback() {
                continue;
            }
            match &network.addr {
                if_addrs::IfAddr::V4(address) => {
                    if let Some(everybody) = address.broadcast {
                        self.send(&question, (everybody, PORT).into());
                    }
                }
                if_addrs::IfAddr::V6(address) if address.ip.is_unicast_link_local() => {
                    self.send(&question, SocketAddrV6::new(GROUP, PORT, 0, network.index.unwrap_or(0)).into());
                }
                if_addrs::IfAddr::V6(_) => {}
            }
        }
    }

    fn message(&mut self, message: &[u8], from: SocketAddr) {
        let Some(here) = wire::read(message) else { return };
        let now = Instant::now();
        let delay = self.stamp().saturating_sub(here.stamp & !TO_ME) as f32 / 1000.0;
        let studio = self.studios.entry(here.id).or_insert_with(|| Studio { name: String::new(), ways: Vec::new(), state: State::Wait, seen: now });
        (studio.name, studio.seen) = (here.name, now);
        match studio.ways.iter_mut().find(|way| way.to == from) {
            Some(way) => (way.delay, way.seen) = (way.delay * 0.7 + delay * 0.3, now),
            None => studio.ways.push(Way { to: from, delay, seen: now }),
        }
        if here.stamp & TO_ME != 0 {
            studio.state = here.state;
        }
    }

    fn sound(&mut self, frames: &[Frame]) {
        let loudest = frames.iter().flatten().map(|side| side.unsigned_abs()).max().unwrap_or(0);
        self.show(|view| (view.level, view.heard) = ((f32::from(loudest) / 32768.0).max(view.level * 0.9), Some(Instant::now())));
        let Some(studio) = self.settings.studio.and_then(|id| self.studios.get(&id)) else { return };
        let (State::Listen, Some(way)) = (studio.state, studio.ways.first()) else { return };
        for piece in frames.chunks(FRAMES) {
            self.number = self.number.wrapping_add(1);
            self.send(&wire::sound(&self.settings.id, self.number, piece), way.to);
        }
    }

    /// The studio takes the clock of every computer that somebody has chosen before, also while it listens to something else.
    fn tick_of_the_clock(&self, tick: Tick) {
        self.show(|view| view.ticked = Some(Instant::now()));
        let Some(studio) = self.settings.studio.and_then(|id| self.studios.get(&id)) else { return };
        if let (State::Listen | State::Other, Some(way)) = (studio.state, studio.ways.first()) {
            self.send(&wire::clock(&self.settings.id, tick), way.to);
        }
    }

    fn tick(&mut self) {
        let now = Instant::now();
        let chosen = self.settings.studio;
        self.studios.retain(|_, studio| now - studio.seen < FORGOTTEN);
        let way = chosen.and_then(|id| self.studios.get_mut(&id)).and_then(|studio| studio.best(now)).map(|way| (way.to, way.delay, now - way.seen < GONE));
        let good = way.filter(|(_, _, good)| *good);
        if self.searched.is_none_or(|then| now - then > if good.is_some() { SEARCH } else { HELLO }) {
            self.searched = Some(now);
            self.search();
        }
        if let Some((to, _, _)) = way
            && self.greeted.is_none_or(|then| now - then > HELLO)
        {
            self.greeted = Some(now);
            self.send(&wire::hello(&self.settings.id, self.stamp() | TO_ME, &self.title), to);
        }
        let mut studios: Vec<_> = self.studios.iter().map(|(id, studio)| (*id, studio.name.clone())).collect();
        studios.sort_by(|a, b| (&a.1, a.0).cmp(&(&b.1, b.0)));
        let state = chosen.and_then(|id| self.studios.get(&id)).map(|studio| (studio.state, studio.name.clone()));
        self.show(|view| {
            view.studios = studios;
            view.way = good.map(|(to, delay, _)| (to.ip().to_canonical(), delay));
            view.phase = match (chosen, &state, good) {
                (None, ..) => Phase::Alone,
                (Some(_), Some((state, _)), Some(_)) => Phase::Connected(*state),
                _ => Phase::Lost,
            };
            if let Some((_, name)) = state {
                view.name = name;
            }
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_cable_is_preferred_and_the_wifi_takes_over() {
        let start = Instant::now();
        let (wifi, cable): (SocketAddr, SocketAddr) = (([192, 168, 4, 1], PORT).into(), ([192, 168, 88, 2], PORT).into());
        let mut studio = Studio {
            name: String::new(),
            state: State::Listen,
            seen: start,
            ways: vec![Way { to: wifi, delay: 3.0, seen: start }, Way { to: cable, delay: 0.4, seen: start }],
        };
        assert_eq!(studio.best(start).map(|way| way.to), Some(cable));
        // Slightly quicker answers do not make it jump.
        studio.ways[1].delay = 0.3;
        assert_eq!(studio.best(start).map(|way| way.to), Some(cable));
        // Somebody pulls the cable.
        let later = start + GONE + Duration::from_secs(1);
        studio.ways[1].seen = later;
        studio.ways[1].delay = 3.0;
        assert_eq!(studio.best(later).map(|way| way.to), Some(wifi));
        assert_eq!(studio.best(later).map(|way| way.to), Some(wifi), "it does not go back to the cable, which was quicker");
        assert!(studio.best(later + GONE * 9).is_none());
    }
}
