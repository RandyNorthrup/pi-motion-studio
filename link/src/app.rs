//! The window: one sentence that says how things are, the button that is needed now, and the level.

use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex, PoisonError};
use std::time::{Duration, Instant};

use eframe::egui::{self, Align, Color32, ComboBox, CornerRadius, FontData, FontDefinitions, FontFamily, FontId, Frame, Layout, Margin, RichText, Sense, Stroke, vec2};

use crate::capture;
use crate::midi;
use crate::net::{Event, Phase, View};
use crate::wire::State;

const BLACK: Color32 = Color32::from_rgb(0x0d, 0x0c, 0x0b);
const PANEL: Color32 = Color32::from_rgb(0x17, 0x16, 0x14);
const KEY: Color32 = Color32::from_rgb(0x2e, 0x2b, 0x26);
const BONE: Color32 = Color32::from_rgb(0xf2, 0xef, 0xe9);
const SOFT: Color32 = Color32::from_rgb(0xa3, 0x9d, 0x92);
const AMBER: Color32 = Color32::from_rgb(0xff, 0xab, 0x2e);
const RED: Color32 = Color32::from_rgb(0xe5, 0x39, 0x2a);
const GREEN: Color32 = Color32::from_rgb(0x7b, 0xd8, 0x8f);

const ALL: &str = "Everything this computer plays";
const NO_CLOCK: &str = "No MIDI clock";

pub fn run(view: Arc<Mutex<View>>, events: Sender<Event>) -> eframe::Result {
    let window = egui::ViewportBuilder::default().with_inner_size([420.0, 500.0]).with_resizable(false).with_maximize_button(false).with_icon(icon());
    let options = eframe::NativeOptions { viewport: window, centered: true, ..Default::default() };
    eframe::run_native(
        "Motion Studio Link",
        options,
        Box::new(|context| {
            style(&context.egui_ctx);
            Ok(Box::new(App { view, events, devices: Vec::new(), ports: Vec::new(), looked: None, level: 0.0 }))
        }),
    )
}

/// The same beam of light as on the controls page of the studio.
fn icon() -> egui::IconData {
    let side = 64u32;
    let rgba = (0..side * side)
        .flat_map(|n| {
            let (x, y) = (f64::from(n % side), f64::from(n / side));
            let edge = (x - 14.0) / 40.0;
            let beam = (14.0..54.0).contains(&x) && y >= 28.0 - edge * 16.0 && y <= 36.0 + edge * 16.0;
            let lamp = (8.0..16.0).contains(&x) && (26.0..38.0).contains(&y);
            if lamp { BONE } else if beam { AMBER } else { BLACK }.to_array()
        })
        .collect();
    egui::IconData { rgba, width: side, height: side }
}

fn style(context: &egui::Context) {
    let mut fonts = FontDefinitions::empty();
    for (name, family, data) in [
        ("medium", FontFamily::Proportional, &include_bytes!("../../motion_studio/assets/fonts/BarlowSemiCondensed-Medium.ttf")[..]),
        ("semibold", FontFamily::Name("bold".into()), &include_bytes!("../../motion_studio/assets/fonts/BarlowSemiCondensed-SemiBold.ttf")[..]),
    ] {
        fonts.font_data.insert(name.into(), Arc::new(FontData::from_static(data)));
        fonts.families.insert(family, vec![name.into()]);
    }
    fonts.families.insert(FontFamily::Monospace, vec!["medium".into()]);
    context.set_fonts(fonts);
    context.set_theme(egui::Theme::Dark);
    context.all_styles_mut(|style| {
        style.spacing.item_spacing = vec2(8.0, 10.0);
        style.spacing.button_padding = vec2(16.0, 10.0);
        for (kind, size) in [(egui::TextStyle::Body, 17.0), (egui::TextStyle::Button, 17.0), (egui::TextStyle::Small, 15.0)] {
            style.text_styles.insert(kind, FontId::proportional(size));
        }
        let visuals = &mut style.visuals;
        visuals.override_text_color = Some(BONE);
        visuals.panel_fill = BLACK;
        visuals.window_fill = PANEL;
        visuals.window_stroke = Stroke::new(1.0, KEY);
        visuals.selection.bg_fill = AMBER;
        visuals.selection.stroke = Stroke::new(1.0, BLACK);
        let widgets = &mut visuals.widgets;
        for widget in [&mut widgets.inactive, &mut widgets.hovered, &mut widgets.active, &mut widgets.open] {
            widget.corner_radius = CornerRadius::same(6);
            widget.bg_stroke = Stroke::NONE;
            widget.expansion = 0.0;
            (widget.weak_bg_fill, widget.bg_fill) = (KEY, KEY);
        }
        widgets.hovered.weak_bg_fill = KEY.gamma_multiply(1.3);
    });
}

fn bold(text: impl Into<String>, size: f32) -> RichText {
    RichText::new(text).font(FontId::new(size, FontFamily::Name("bold".into())))
}

struct App {
    view: Arc<Mutex<View>>,
    events: Sender<Event>,
    devices: Vec<String>,
    ports: Vec<String>,
    looked: Option<Instant>,
    level: f32,
}

impl App {
    fn send(&self, event: Event) {
        let _ = self.events.send(event);
    }

    fn sentence(view: &View) -> (String, String) {
        let name = &view.name;
        match view.phase {
            Phase::Alone if view.studios.is_empty() => ("Looking for a studio".into(), "Connect this computer to the Raspberry Pi with a network cable, or join the Wi-Fi of the studio.".into()),
            Phase::Alone => ("Studio found".into(), "It gets the sound of this computer while you are connected.".into()),
            Phase::Lost => ("No connection".into(), format!("Looking for {}. Is the cable in, or this computer on the Wi-Fi of the studio?", if name.is_empty() { "the studio" } else { name })),
            Phase::Connected(State::Wait) => ("Almost there".into(), format!("Now choose this computer on the controls page of {name}, under Show or under System, Audio input.")),
            Phase::Connected(State::Listen) => ("The show follows this computer".into(), "Play your music. This window can be minimized.".into()),
            Phase::Connected(State::Other) => ("Standing by".into(), format!("{name} listens to another audio input now. The controls page can change that.")),
        }
    }

    fn meter(&mut self, ui: &mut egui::Ui, view: &View) {
        let heard = view.heard.is_some_and(|then| then.elapsed() < Duration::from_millis(250));
        let now = if heard { (view.level.max(1e-4).log10() * 20.0 / 48.0 + 1.0).clamp(0.0, 1.0) } else { 0.0 };
        self.level = now.max(self.level - 0.04);
        let (area, _) = ui.allocate_exact_size(vec2(ui.available_width(), 18.0), Sense::hover());
        let count = 40;
        let step = area.width() / count as f32;
        for n in 0..count {
            let place = n as f32 / count as f32;
            let color = if place >= self.level { KEY } else if place < 0.65 { GREEN } else if place < 0.875 { AMBER } else { RED };
            let left = area.left() + n as f32 * step;
            ui.painter().rect_filled(egui::Rect::from_min_size(egui::pos2(left, area.top()), vec2(step - 2.0, area.height())), 1.0, color);
        }
    }

    fn sound(&mut self, ui: &mut egui::Ui, view: &View) {
        ui.label(bold("Sound to send", 17.0));
        let mut chosen = view.source.clone();
        let box_ = ComboBox::from_id_salt("source").width(ui.available_width()).height(220.0).selected_text(chosen.as_deref().unwrap_or(ALL)).show_ui(ui, |ui| {
            ui.selectable_value(&mut chosen, None, ALL);
            for device in &self.devices {
                ui.selectable_value(&mut chosen, Some(device.clone()), format!("Input: {device}"));
            }
        });
        if box_.response.clicked() || self.looked.is_none() {
            self.looked = Some(Instant::now());
            (self.devices, self.ports) = (capture::devices(), midi::ports());
        }
        if chosen != view.source {
            self.send(Event::Source(chosen));
        }
    }

    /// DJ and music programs can tell their tempo with this. It is off at first, because on Windows only one program can use a MIDI input.
    fn clock(&mut self, ui: &mut egui::Ui, view: &View) {
        ui.label(bold("Beat to send", 17.0));
        let mut chosen = view.midi.clone();
        let box_ = ComboBox::from_id_salt("midi").width(ui.available_width()).height(160.0).selected_text(chosen.as_deref().unwrap_or(NO_CLOCK)).show_ui(ui, |ui| {
            ui.selectable_value(&mut chosen, None, NO_CLOCK);
            for port in &self.ports {
                ui.selectable_value(&mut chosen, Some(port.clone()), format!("MIDI clock: {port}"));
            }
        });
        if box_.response.clicked() {
            self.ports = midi::ports();
        }
        if chosen != view.midi {
            self.send(Event::Midi(chosen));
        } else if let Some(problem) = &view.midi_problem {
            ui.label(RichText::new(problem).color(AMBER).size(15.0));
        } else if view.midi.is_some() {
            let ticks = view.ticked.is_some_and(|then| then.elapsed() < Duration::from_secs(1));
            ui.label(RichText::new(if ticks { "The clock is coming in." } else { "No clock comes from it yet." }).color(if ticks { GREEN } else { SOFT }).size(15.0));
        }
    }
}

impl eframe::App for App {
    fn ui(&mut self, ui: &mut egui::Ui, _: &mut eframe::Frame) {
        let view = self.view.lock().unwrap_or_else(PoisonError::into_inner).clone();
        let connected = matches!(view.phase, Phase::Connected(_));
        egui::CentralPanel::default().frame(Frame::new().fill(BLACK).inner_margin(Margin::same(18))).show(ui, |ui| {
            let (title, help) = Self::sentence(&view);
            let live = view.phase == Phase::Connected(State::Listen);
            ui.label(bold(title, 27.0).color(if live { AMBER } else { BONE }));
            ui.label(RichText::new(help).color(SOFT));
            ui.add_space(4.0);
            if view.phase == Phase::Alone {
                for (id, name) in &view.studios {
                    let button = egui::Button::new(bold(format!("Connect to {name}"), 18.0).color(BLACK)).fill(BONE).min_size(vec2(ui.available_width(), 52.0));
                    if ui.add(button).clicked() {
                        self.send(Event::Connect(*id));
                    }
                }
            } else {
                self.meter(ui, &view);
                if let Some(problem) = &view.problem {
                    ui.label(RichText::new(problem).color(AMBER));
                }
            }
            ui.add_space(4.0);
            self.sound(ui, &view);
            self.clock(ui, &view);
            if view.phase != Phase::Alone {
                ui.with_layout(Layout::bottom_up(Align::Min), |ui| {
                    ui.add_space(10.0);
                    ui.horizontal(|ui| {
                        if ui.button("Disconnect").clicked() {
                            self.send(Event::Disconnect);
                        }
                        if let (true, Some((address, delay))) = (connected, view.way) {
                            ui.label(RichText::new(format!("{address}, answers in {delay:.0} ms")).color(SOFT).size(15.0));
                        }
                    });
                });
            }
        });
        ui.ctx().request_repaint_after(Duration::from_millis(if connected { 33 } else { 250 }));
    }
}
