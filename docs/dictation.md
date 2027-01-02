# Dictation in the Claude chat

Speak a question instead of typing it. In the chat of a vacancy, **🎤 Dictate** records from the browser's microphone and puts the recognized text into the message box. You read it, fix it if needed and send it with **Ask Claude** as usual: the button itself never sends anything to Claude.

It works the same in the queue panel and on the vacancy page, on a computer and on a phone. The phone is the reason it exists: the dictation tools of the desktop are not at hand there.

## How to use it

1. Press **🎤 Dictate**, or `M` when the cursor is not in a field. The first time, the browser asks for the microphone.
2. Speak. The button turns into **■ Stop** and counts the seconds.
3. Press **■ Stop** (or `M`, `Space` or `Enter`). The text comes back in a second or two and lands in the box.

- **Where the text goes.** Where the cursor was in the box, replacing a selection if there is one, with a space added on either side where words would stick together. A box that was not touched gets it at the end. On a computer the cursor is then in the box, right after the text; on a phone the keyboard is not brought up.
- **Cancel** while you speak drops the recording: nothing is sent anywhere. After **Stop**, while the text is awaited, it ends the wait and keeps the recording ([below](#when-the-recognition-fails)).
- **Nothing was heard**: the page says so and leaves the box alone.
- **A long recording** stops by itself after 10 minutes and is recognized like any other.
- **The keys belong to the recording** while it runs: `M`, `Space` or `Enter` stop it, and the keys of the queue (`J`, `K`, `I`, `X`, `A` and the others) do nothing, so a stray key cannot decide a vacancy while you speak. Typing in a field works as usual.
- **Redraws do not interrupt it.** The chat is redrawn while an answer is pending and when an analysis finishes. The recording goes on, and the box keeps its text ([below](#the-box-keeps-its-text)). An answer of Claude that arrives while you speak does not put the cursor into the box, so the keys stay with the recording.
- **Leaving the vacancy ends the recording.** When the panel moves to another vacancy, what was said so far is recognized, and the text waits in the box of the vacancy it was spoken for until you open it again. Leaving the page itself (a link, a reload) loses the recording.

## When the recognition fails

The recording stays in the page. The line under the buttons says why it failed and offers **Try again**, which sends the same recording once more, and **Discard**. So a service that was restarting costs a second press, not the speech.

The same when the text does not come at all, as on a phone that lost the network right after **Stop**: **Cancel** ends the wait, and the recording is kept for **Try again**.

## What it needs

**A speech-to-text service on the machine that runs Job Radar.** Job Radar loads no model. It is a client of a service that keeps one warm, reached over a Unix socket:

```
request:   [4 bytes: header length][JSON header: {"language": "ru"}][4 bytes: audio length][audio]
response:  [4 bytes: length][JSON: {"text": "…"} or {"error": "…"}]
```

Lengths are big-endian. The audio is sent as the browser recorded it (WebM/Opus in Chrome, Ogg/Opus in Firefox), so the service has to decode it itself, as one built on ffmpeg does. This is the protocol of the whisper container of [voice-paste](https://github.com/dremdem/push_to_terminal), and its socket is the default:

| `.env` | Default | |
|---|---|---|
| `JOB_RADAR_DICTATION_SOCKET` | `~/.local/state/voice-paste/docker-transcribe.sock` | The socket of the service |

**No service, no button.** The button is drawn only while the socket is there, so without the service the chat looks as before. Start the service and the button appears with the next redraw of the chat or reload of the page.

**Language.** The recording is recognized in the language of the explanations chosen in [Settings](claude.md#settings): Russian or English.

**A secure page.** Browsers give the microphone only to `http://127.0.0.1` / `localhost` and to `https://` pages, so on a phone use the HTTPS address ([usage.md](usage.md#one-address-tailscale)). On plain `http://` at a LAN address the button explains that it cannot record there.

## The box keeps its text

The chat section is redrawn every 3 s while an answer is pending, and the whole panel when an analysis finishes, a note is added or an event is stored. The message box keeps its text, its cursor and the focus through all of these, so you can type or dictate the next question while Claude thinks.

The text also waits for its vacancy: move to another one in the panel and come back, and what you typed or dictated is still in the box. It is cleared when the message is sent. Nothing of it is stored: a reload of the page starts with empty boxes.

## Privacy

- The recording goes from the browser to the Job Radar server and from it to the speech-to-text service on the same machine. Nothing leaves the machine.
- Job Radar does not store the recording, and writes neither it nor the text to its log. What the service keeps or logs is up to the service.
- The microphone is open only while a recording runs: the browser's recording mark goes out at **Stop** or **Cancel**.
- The text goes to Claude only when you press **Ask Claude**.
- The server takes recordings only from its own pages: a request from another site's page is refused by its `Origin`.

## Troubleshooting

**There is no Dictate button.** The socket of the service is not there: the service is not running, or `JOB_RADAR_DICTATION_SOCKET` points elsewhere.

**"This page gets no microphone".** The page is on plain `http://` at an address other than `127.0.0.1`, or the browser has no recorder. Open Job Radar at its HTTPS address.

**"The microphone is not available".** The browser refused it: permission was denied earlier, or there is no microphone. Allow it for the site in the browser's site settings and press the button again.

**"The dictation service is not running".** The socket is there but nothing answers on it, which is what a stopped service leaves behind. Start the service and press **Try again**.

**"Job Radar did not answer".** The page could not reach the server: the network dropped, or the server was restarting. The recording is kept: press **Try again**.

**"Transcribing…" does not end.** The recording or its answer is stuck on the way, usually on a weak mobile network. Press **Cancel**: the wait ends, the recording is kept, and **Try again** sends it once more.

**The text is in the wrong language or garbled.** Check the language of the explanations in Settings; the quality itself is the model of the service.
