//! Turns the sound of any device into what the studio wants: 44100 frames a second with two sides.

use crate::wire::{Frame, RATE};

pub struct Converter {
    channels: usize,
    /// So many frames become one before anything else, for devices with a very high rate.
    group: usize,
    step: f64,
    at: f64,
    last: [f32; 2],
    sum: [f32; 2],
    summed: usize,
}

impl Converter {
    pub fn new(channels: u16, rate: u32) -> Self {
        let group = (rate / RATE).max(1);
        Self {
            channels: usize::from(channels).max(1),
            group: group as usize,
            step: f64::from(rate) / f64::from(group) / f64::from(RATE),
            at: 0.0,
            last: [0.0; 2],
            sum: [0.0; 2],
            summed: 0,
        }
    }

    pub fn push(&mut self, samples: &[f32], out: &mut Vec<Frame>) {
        for frame in samples.chunks_exact(self.channels) {
            self.sum[0] += frame[0];
            self.sum[1] += frame[usize::from(self.channels > 1)];
            self.summed += 1;
            if self.summed == self.group {
                let next = self.sum.map(|side| side / self.group as f32);
                (self.sum, self.summed) = ([0.0; 2], 0);
                self.step_to(next, out);
            }
        }
    }

    /// Draws a line from the last frame to this one, and takes the points that are due.
    fn step_to(&mut self, next: [f32; 2], out: &mut Vec<Frame>) {
        while self.at < 1.0 {
            let part = self.at as f32;
            out.push([0, 1].map(|side| {
                let value = self.last[side] + (next[side] - self.last[side]) * part;
                (value.clamp(-1.0, 1.0) * 32767.0) as i16
            }));
            self.at += self.step;
        }
        self.at -= 1.0;
        self.last = next;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn converted(channels: u16, rate: u32, seconds: usize) -> Vec<Frame> {
        let mut out = Vec::new();
        let mut converter = Converter::new(channels, rate);
        let samples: Vec<f32> = (0..rate as usize * seconds)
            .flat_map(|n| {
                let value = (n as f32 / rate as f32 * 440.0 * std::f32::consts::TAU).sin() * 0.5;
                (0..channels).map(move |channel| if channel == 0 { value } else { -value })
            })
            .collect();
        for piece in samples.chunks(480 * usize::from(channels)) {
            converter.push(piece, &mut out);
        }
        out
    }

    #[test]
    fn every_rate_becomes_the_same() {
        for rate in [22_050, 32_000, 44_100, 48_000, 88_200, 96_000, 192_000] {
            let out = converted(2, rate, 2);
            assert!(out.len().abs_diff(2 * RATE as usize) <= 2, "{rate}: {}", out.len());
            // The pitch stays: so many times does the wave cross zero.
            let crossings = out.windows(2).filter(|pair| pair[0][0] < 0 && pair[1][0] >= 0).count();
            assert!(crossings.abs_diff(880) <= 1, "{rate}: {crossings}");
            assert!(out.iter().map(|frame| frame[0].unsigned_abs()).max().is_some_and(|most| (15_500..=16_400).contains(&most)));
        }
    }

    #[test]
    fn both_sides_stay_apart_and_mono_goes_to_both() {
        assert!(converted(2, 48_000, 1).iter().all(|[left, right]| (left + right).abs() <= 1));
        assert!(converted(1, 48_000, 1).iter().all(|[left, right]| left == right));
        assert!(converted(6, 48_000, 1).iter().all(|[left, right]| (left + right).abs() <= 1));
    }
}
