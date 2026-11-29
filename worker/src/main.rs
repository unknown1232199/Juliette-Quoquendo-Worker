use serde::{Deserialize, Serialize};
use std::cell::RefCell;
use std::io::{self, BufRead, Write};
use std::path::Path;

#[derive(Deserialize)]
struct Request {
    data_dir: String,
    voice: String,
    text: String,
}

#[derive(Serialize)]
struct Response {
    ok: bool,
    wav_base64: Option<String>,
    error: Option<String>,
}

thread_local! {
    static VOICE_CACHE: RefCell<Option<(String, String, quoquendo::Voice)>> =
        const { RefCell::new(None) };
}

fn handle(line: &str) -> Response {
    let request: Request = match serde_json::from_str(line) {
        Ok(value) => value,
        Err(error) => return failure(format!("invalid request: {error}")),
    };

    if request.text.trim().is_empty() {
        return failure("text must not be empty".to_string());
    }
    if request.text.chars().count() > 4000 {
        return failure("text exceeds the 4000-character limit".to_string());
    }

    let generated = VOICE_CACHE.with(|cache| {
        let mut cache = cache.borrow_mut();
        let cache_matches = cache.as_ref().is_some_and(|(data_dir, voice, _)| {
            data_dir == &request.data_dir && voice.eq_ignore_ascii_case(&request.voice)
        });

        if !cache_matches {
            let voice = quoquendo::Voice::find(
                Path::new(&request.data_dir),
                &request.voice,
            ).map_err(|error| format!("voice load failed: {error}"))?;
            *cache = Some((request.data_dir.clone(), request.voice.clone(), voice));
        }

        let voice = &cache.as_ref().expect("voice cache populated").2;
        let speech = voice.say(&request.text)
            .map_err(|error| format!("speech generation failed: {error}"))?;
        quoquendo::export::encode(&speech, quoquendo::export::Format::Wav, None)
            .map_err(|error| format!("WAV encoding failed: {error}"))
    });

    let wav = match generated {
        Ok(value) => value,
        Err(error) => return failure(error),
    };

    Response {
        ok: true,
        wav_base64: Some(base64::Engine::encode(
            &base64::engine::general_purpose::STANDARD,
            wav,
        )),
        error: None,
    }
}

fn failure(message: String) -> Response {
    Response { ok: false, wav_base64: None, error: Some(message) }
}

fn main() {
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = stdout.lock();

    for line in stdin.lock().lines() {
        let response = match line {
            Ok(line) => handle(&line),
            Err(error) => failure(format!("stdin read failed: {error}")),
        };
        let encoded = serde_json::to_string(&response)
            .unwrap_or_else(|_| r#"{"ok":false,"wav_base64":null,"error":"response serialization failed"}"#.to_string());
        if writeln!(out, "{encoded}").is_err() || out.flush().is_err() {
            break;
        }
    }
}
