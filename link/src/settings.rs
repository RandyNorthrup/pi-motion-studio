//! What the app remembers, in a small file.

use std::path::PathBuf;

use serde::{Deserialize, Serialize};

use crate::wire::Id;

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    /// By this number the studio knows the computer again.
    pub id: Id,
    /// The studio to connect to as soon as it is there.
    pub studio: Option<Id>,
    /// The device to listen to, or nothing for all that the computer plays.
    pub source: Option<String>,
    /// The MIDI input whose clock the studio gets. An input that is in use here may be closed for other programs.
    pub midi: Option<String>,
}

fn file() -> Option<PathBuf> {
    Some(dirs::config_dir()?.join("motion-studio-link").join("settings.json"))
}

impl Settings {
    pub fn load() -> Self {
        let mut settings: Self = file()
            .and_then(|path| std::fs::read(path).ok())
            .and_then(|text| serde_json::from_slice(&text).ok())
            .unwrap_or_default();
        if settings.id == Id::default() {
            getrandom::fill(&mut settings.id).expect("the computer has random numbers");
            settings.save();
        }
        settings
    }

    pub fn save(&self) {
        let Some(path) = file() else { return };
        let written = path.parent().map(std::fs::create_dir_all).transpose().and_then(|_| {
            std::fs::write(&path, serde_json::to_vec_pretty(self).map_err(std::io::Error::other)?)
        });
        if let Err(error) = written {
            eprintln!("cannot save {}: {error}", path.display());
        }
    }
}
