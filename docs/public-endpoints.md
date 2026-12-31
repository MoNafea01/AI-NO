# Public endpoints: design

Status: built, for the Docker server and the local app. It adds to
[endpoints.md](endpoints.md). Scope: programs on other computers can call a published model that runs on the user's own computer or on their Docker server, for tests and demos, through a tunnel (ngrok).

**Only `POST /api/v1/predict/<name>` ever becomes public.** Never the editor, the rest of the API, or `/docs`.

## What the user does

1. Publishes an inference flow, as today.
2. Turns on **Public address** on its Endpoint tab. The first time, AI-NO asks for the user's own ngrok token and says what becomes
   public.
3. Copies the address, such as `https://<your ngrok domain>/api/v1/predict/iris`, and uses it with the same key.
4. Turns it off, or closes AI-NO.

- It is off for every flow, and off again each time AI-NO opens. It also turns off by itself after 8 hours. Nobody is public because
  they forgot.
- While it is on, the Endpoint tab and the list in Inference show **Public**.
- The examples for Python, curl and PowerShell use the public address while it is on.
- Monitoring counts these requests like any other.

## Why not a tunnel to AI-NO itself

The local edition has no login. `LocalOnlyMiddleware` refuses whatever does not come from this computer, by the sender, the `Host` and
the `Origin`. A tunnel sends from this computer, so only `Host` still stops it, and `ngrok http 8900 --host-header=rewrite` takes that
away too. Whoever has the address could then change projects, save files in any folder, and have a Loader open a `.joblib`, which runs
the code in it.

So `LocalOnlyMiddleware` stays as it is, and the tunnel never gets port 8900.

## On the user's computer

```
other computer ──https──► ngrok ──► public app, 127.0.0.1:<free port> ──► serving process
                                    only POST /predict/<name>
browser ──────────────────────────► AI-NO, 127.0.0.1:8900 (as today)
```

- **The public app** is a second, small FastAPI application in the same process. It includes `predict_router` and nothing else, with no
  `/docs` and no web UI. It uses the same `db_client`, `serving` and `monitor`, so keys, versions and Monitoring need no new code.
- It has its own `uvicorn.Server` on a free port of 127.0.0.1. It starts with the first public flow and ends with the last.
- **Which flows are public** is a set in memory. One that is not in it gets the same 401 as a wrong key, so names can't be found out.
- **The tunnel** is behind a small interface, `start(port) -> address` and `stop()`, so that another provider can be added later.
- The ngrok token is kept where the sign-in to a server is kept. It is never logged, synced, or sent back to the page.

## On a Docker server

A server already has accounts and answers whoever has the key, so nothing changes in the application:

- nginx gets a second `server` block on port 8081, in `nginx/public.conf`. It passes `POST /api/v1/predict/<name>` to `serving` and
  answers 404 to the rest. It makes the address again from the name: nginx and the API read `..%2F` differently, so passing on what
  was sent could reach another part of the API. The port is not published in Compose.
- An `ngrok` container in a Compose profile, `public`, opens the tunnel to `nginx:8081`. It takes `NGROK_AUTHTOKEN` from
  `src/docker/.env`. Its network has only nginx in it, not the database. It does not start again by itself after a restart.
- The owner of the server turns it on for all of it: `docker compose --profile public up -d`. Every running endpoint is then
  reachable with its key, so there is no switch for each flow.

Sign-up and sign-in stay off the tunnel. That also keeps the sign-in limit working: it counts by address, and behind a tunnel everybody
has the same one.

## Limits

They hold for the public address only:

| | Limit | Why |
|---|---|---|
| Size of a request | 10 MB (200 MB on this computer) | One request must not fill the memory |
| Requests at the same time | 8 for each endpoint, as on a server | The computer stays usable |
| Requests in a minute | 60 for each endpoint, and 120 for all, wrong keys included | A flood stops before the database |

The limit for all can't be by sender: everybody comes from the tunnel. A few more are allowed at once: 20 for
each endpoint and 40 for all.

## What the user is told

Before the first time, in the dialog:

- Anyone with the address and the key can use the model, and see what it answers. **New key** stops the old one at once.
- Requests and answers pass through ngrok.
- It answers only while AI-NO is open and the computer is awake, for 8 hours at most.

The free plan of ngrok allows 20,000 requests and 1 GB of answers a month, and then stops until the next one.

| What went wrong | What the page says |
|---|---|
| The token is wrong | ngrok refused the token. Copy it again from the ngrok dashboard |
| No internet when it is turned on | ngrok could not be reached. Check your internet connection |
| Another tunnel has the account | Your ngrok account is used by another tunnel. Close that one first |

Not built: the page does not notice when the tunnel is lost later, or when the quota of the month is used. The
`ngrok` package connects again by itself: after two minutes without internet, the same address answered again (2026-12-31).

The warning page of the free plan is no problem: ngrok shows it for GET requests of browsers, and a prediction is a POST.

## Tests

- The public app answers 404 to `/api/v1/projects`, `/api/v1/health`, `/docs` and `/`.
- A flow that is not public gets 401 with its right key, and the same text as a wrong key.
- 413, 429 and 503 at the limits, and none of them on 127.0.0.1:8900.
- Turning it off, stopping the endpoint, deleting the flow and closing AI-NO each end the public address.
- The token is in no log and in no answer of the API.
- `LocalOnlyMiddleware` still refuses a request with the `Host` of a tunnel.

They use a false tunnel, so CI needs no ngrok account.

## The ngrok package

`ngrok` 1.8.0 (MIT or Apache 2.0) needs no other library and no program of ngrok. It is 3.7 MB to download and adds 10 MB to the
installed app. It works in the Python of the installer, and a scan with Windows Defender found nothing (2026-12-31).

## Not in it

- Opening the editor or running workflows from outside. The server edition is for that.
- Hosting that is always on. That is an own server with Docker, see the readme.
- Calls from the JavaScript of other websites (CORS), which would put the key in the page.
- Other providers. Cloudflare's quick tunnels need no account, but get a new address every time.
