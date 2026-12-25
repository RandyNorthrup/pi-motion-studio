//! The messages between this app and the studio. `motion_studio/lightshow/link.py` is the other end and explains them.

use crate::midi::Tick;

pub const PORT: u16 = 47800;
pub const GROUP: std::net::Ipv6Addr = std::net::Ipv6Addr::new(0xff02, 0, 0, 0, 0, 0, 0x4d53, 0x544c);
pub const RATE: u32 = 44_100;
/// Frames of sound in a message. Together with its head it passes through every network in one piece.
pub const FRAMES: usize = 300;

const MAGIC: &[u8; 4] = b"MSL1";
const SEARCH: u8 = 1;
const HELLO: u8 = 2;
const HERE: u8 = 3;
const SOUND: u8 = 4;
const CLOCK: u8 = 5;

pub type Id = [u8; 16];
pub type Frame = [i16; 2];

/// What the studio does with this computer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    /// Somebody has to choose it as audio input first.
    Wait,
    /// The show moves to it.
    Listen,
    /// The studio knows it, but listens to something else.
    Other,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Here {
    pub state: State,
    pub stamp: u64,
    pub id: Id,
    pub name: String,
}

fn head(kind: u8) -> Vec<u8> {
    let mut message = MAGIC.to_vec();
    message.push(kind);
    message
}

pub fn search(stamp: u64) -> Vec<u8> {
    let mut message = head(SEARCH);
    message.extend(stamp.to_be_bytes());
    message
}

pub fn hello(id: &Id, stamp: u64, name: &str) -> Vec<u8> {
    let mut message = head(HELLO);
    message.extend(id);
    message.extend(stamp.to_be_bytes());
    let mut end = name.len().min(48);
    while !name.is_char_boundary(end) {
        end -= 1;
    }
    message.extend(&name.as_bytes()[..end]);
    message
}

pub fn sound(id: &Id, number: u32, frames: &[Frame]) -> Vec<u8> {
    let mut message = head(SOUND);
    message.extend(id);
    message.extend(number.to_be_bytes());
    for [left, right] in frames {
        message.extend(left.to_le_bytes());
        message.extend(right.to_le_bytes());
    }
    message
}

pub fn clock(id: &Id, tick: Tick) -> Vec<u8> {
    let mut message = head(CLOCK);
    message.extend(id);
    message.extend(tick.stamp.to_be_bytes());
    message.extend(tick.number.to_be_bytes());
    message.push(u8::from(tick.placed) | u8::from(!tick.playing) << 1);
    message
}

pub fn read(message: &[u8]) -> Option<Here> {
    let body = message.strip_prefix(MAGIC)?.strip_prefix(&[HERE])?;
    let (state, body) = body.split_first()?;
    let (stamp, body) = body.split_first_chunk::<8>()?;
    let (id, name) = body.split_first_chunk::<16>()?;
    Some(Here {
        state: match state {
            0 => State::Wait,
            1 => State::Listen,
            _ => State::Other,
        },
        stamp: u64::from_be_bytes(*stamp),
        id: *id,
        name: String::from_utf8_lossy(name).chars().filter(|c| !c.is_control()).take(48).collect(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_answer_is_read() {
        let mut message = b"MSL1\x03\x01".to_vec();
        message.extend(7u64.to_be_bytes());
        message.extend([9; 16]);
        message.extend("Büh\nne".as_bytes());
        assert_eq!(read(&message), Some(Here { state: State::Listen, stamp: 7, id: [9; 16], name: "Bühne".into() }));
    }

    #[test]
    fn anything_else_is_ignored() {
        for message in [&b""[..], b"MSL1", b"MSL1\x03", b"MSL1\x03\x01\0\0\0", b"MSL1\x02aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", b"HTTP/1.1 200 OK and more of that"] {
            assert_eq!(read(message), None);
        }
    }

    #[test]
    fn a_long_name_is_cut_between_letters() {
        let message = hello(&[0; 16], 0, &"ü".repeat(40));
        assert!(std::str::from_utf8(&message[29..]).is_ok_and(|name| name.chars().count() == 24));
    }

    #[test]
    fn a_tick_is_packed_as_the_studio_expects_it() {
        // The same bytes are in tests/test_sound.py.
        let tick = Tick { stamp: 1_500_000, number: 97, placed: true, playing: false };
        assert_eq!(clock(&[7; 16], tick), [&b"MSL1\x05"[..], &[7; 16], &[0, 0, 0, 0, 0, 0x16, 0xe3, 0x60, 0, 0, 0, 97, 3]].concat());
    }

    #[test]
    fn sound_fits_into_one_piece() {
        assert!(sound(&[0; 16], 1, &[[1, 2]; FRAMES]).len() <= 1232);
        assert_eq!(sound(&[0; 16], 1, &[[1, -2]])[21..], [0, 0, 0, 1, 1, 0, 0xfe, 0xff]);
    }
}
