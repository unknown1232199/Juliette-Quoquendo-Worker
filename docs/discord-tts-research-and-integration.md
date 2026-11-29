# Discord TTS research for Juliette

Research note: 2026-11-29

This document records implementation patterns reviewed from public Discord TTS projects. It is an architecture reference, not copied source code. Keep Juliette's existing bot commands, Loquendo provider, and RVC stage intact when applying these ideas.

## Target behavior

A message in the configured Discord text channel should be spoken automatically in Juliette's configured voice channel:

1. Receive the Discord message event.
2. Ignore bots, webhooks, empty/unsupported messages, and command messages that should not be read.
3. Confirm the message belongs to the configured text channel for that guild.
4. Normalize Discord-specific content (mentions, custom emoji, URLs, attachments) into readable text.
5. Add a speech job to that guild's FIFO queue.
6. Generate the base WAV using the currently selected TTS provider.
7. Pass the WAV through `rvc_stage.process_tts_audio()` when RVC is enabled.
8. Play only the returned audio in the configured voice connection.
9. Remove temporary audio and continue with the next queued job.

The TTS provider is only the audio source. RVC remains the final voice conversion stage.

## Useful patterns found

### 1. Voicely: selected text channel and automatic reading

Repository: https://github.com/amelielavender/voicely

Relevant files reviewed: `cogs/tts.py`, `cogs/guild_prefs.py`, and `main.py`.

Useful ideas:
- A Discord message listener watches a configured text channel without requiring a command on every message.
- The selected text-channel ID is stored per guild, so the setting survives a restart.
- TTS functionality is separated into a Cog.
- A queue prevents multiple messages from trying to speak over each other.
- Message cleanup translates user mentions and custom emoji into readable names.

Important issues in the example that Juliette must not copy:
- It creates a new queue fallback object on lookup and uses a fragile list-based queue.
- It writes every utterance to one predictable MP3 path per guild, which can collide.
- Synthesis and file writing happen synchronously in the event loop.
- Its listener contains a long-running sleep loop, which can block useful event handling.
- Some SQLite connections are not closed on every early-return path.
- Its voice-join logic depends on the sender being in a voice channel. Juliette should use its own configured/selected voice destination where available.

### 2. Devi-Discord-Bot: per-guild background queue

Repository: https://github.com/DeviOrg/Devi-Discord-Bot

The project documentation describes a separate queue and background worker per guild, with each item carrying the text and voice settings. It also synthesizes the next item while the current item is playing.

Useful ideas:
- One independent worker per guild.
- FIFO playback rather than starting overlapping audio.
- Queue items capture the settings that were selected when the message arrived.
- Idle disconnect behavior is controlled by a timeout rather than a blocking listener loop.

### 3. TalkBot: message-to-speech product behavior

Repository: https://github.com/nullabork/talkbot

The README describes reading text-channel messages aloud, multiple provider support, per-user voice customization, and a local Kokoro provider. This is useful as a reference for provider separation and per-user preferences, but Juliette should not replace its RVC pipeline with Kokoro or another direct TTS voice.

## Integration rules for Juliette

### Message listener

- Keep the listener lightweight; it should validate and enqueue only.
- Ignore `message.author.bot`, webhook messages, empty content, and messages from channels other than the configured text channel.
- Prevent command loops: do not read bot commands, slash-command-generated notices, or messages from Juliette itself.
- Keep channel selection scoped by guild. Never let a setting in one server affect another.
- Normalize mentions safely: resolve known users/roles/channels; use a neutral fallback when the object is unavailable.
- Convert custom emoji to their names, strip or summarize links, and describe attachments instead of attempting to speak binary content.
- Apply a configurable maximum text length and truncate at a sensible sentence boundary.

### Queue and playback

- Use `asyncio.Queue` per guild, with one long-lived consumer task per guild.
- Do not poll with `while is_playing()` or sleep inside `on_message`.
- Queue jobs should contain the text, author display name, guild ID, and the selected provider/model settings snapshot.
- Set a queue limit and define what happens when full (reject or drop oldest with a clear log); never allow unbounded memory growth.
- Use a unique temporary WAV path per job, or an in-memory audio source if the current player supports it.
- Start the next item from the audio player's completion callback via a thread-safe handoff to the event loop.
- Handle disconnects and playback errors by logging the failure, cleaning the current job, and allowing the worker to recover.
- On leave/stop, cancel or drain the queue deliberately and clean temporary files.

### RVC boundary

The existing boundary in this repository remains the source of truth:

```text
Discord text
  -> selected TTS provider creates WAV
  -> rvc_stage.process_tts_audio(WAV, config)
  -> RVC Engine returns converted WAV
  -> Discord voice playback
```

- Do not call the RVC Engine directly from the Discord message listener.
- Do not send the unconverted provider WAV to Discord when RVC is enabled and fallback is disabled.
- Keep RVC off by default until the remote service and selected model pass a real conversion test.
- Preserve the existing fallback setting and make any fallback visible in logs.
- Keep the existing Loquendo/manual TTS route available.

### Persistence and controls

Store per-guild text-channel ID, voice-channel ID, enabled state, queue limit, and idle timeout using the bot's existing configuration/database mechanism. Do not introduce a second competing settings store in this Worker repository.

The eventual Discord controls should be able to:
- Set or clear the watched text channel.
- Set or clear the playback voice channel.
- Enable/disable automatic reading.
- Show current status and queue length.
- Skip the current utterance, clear the queue, and leave voice.
- Report whether RVC is enabled and which model is selected without exposing API keys.

## Scope and current limitation

The active Discord Cog and its live configuration are not part of this repository. Therefore this research update does not claim to have changed the running Wispbyte bot or wired automatic reading into its live `loquendo.py`.

When the actual Cog source is available, implement the listener and queue there, then route every successful WAV from its shared synthesis method through `rvc_stage.process_tts_audio()`. This keeps manual TTS and automatic reading on the same RVC path.

## References

- Voicely: https://github.com/amelielavender/voicely
- Devi-Discord-Bot: https://github.com/DeviOrg/Devi-Discord-Bot
- TalkBot: https://github.com/nullabork/talkbot
