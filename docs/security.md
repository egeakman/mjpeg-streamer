# Security

mjpeg-streamer is made for home and small networks. For the internet, put it behind a reverse proxy such as [Caddy](https://caddyserver.com/) or
[nginx](https://nginx.org/) that handles HTTPS and logins, and keep mjpeg-streamer on `localhost`. A proxy that passes on the visitor's
`Host` header, as Caddy does by default, needs its domain in `allowed_hosts` or `--allowed-hosts`.

## Defaults

| Protection | Default | Change it with |
|---|---|---|
| Listen address | `localhost`, so other machines cannot connect | `host`, `--host` |
| Host header check | On when every address is loopback. Other host names get HTTP 403. | `allowed_hosts`, `--allowed-hosts` |
| Viewer limits | 256 in total and 64 per stream. More viewers get HTTP 503. | `max_viewers`, `max_viewers_per_stream` |
| Stalled viewers | Disconnected after 10 s without progress | `write_timeout` |
| Idle connections | Closed after 75 s without a request | |
| Index page | Not embeddable, no referrer, no caching | |
| Streams | Embeddable in pages on other sites | |
| Stream names from the command line | Built from the source without its user, password, query string, a path that holds parameters, or properties such as `user-pw=` and `token=` | |

## Options

| Option | Library | Command line |
|---|---|---|
| Password | `Server(auth=("user", "password"))` | `--auth user:password` or `MJPEG_STREAMER_AUTH` |
| HTTPS | `Server(ssl_context=context)` | `--tls-cert cert.pem --tls-key key.pem` |
| Accepted host names | `Server(allowed_hosts=["camera.local"])` | `--allowed-hosts camera.local` |

The server accepts the listed names in addition to `localhost`, `127.0.0.1`, `::1` and its listen addresses.

The password uses HTTP Basic authentication, which browsers, [VLC](https://www.videolan.org/vlc/), [Home Assistant](https://www.home-assistant.io/) and [OctoPrint](https://octoprint.org/) support. It travels
readably over plain HTTP, so combine it with HTTPS outside your own network. The server does not slow down repeated
guesses, so use a long random password.

## Share streams on your network

Listening on a LAN address or `0.0.0.0` lets anyone who can reach it watch. Also set a password or accepted host
names, or any web page opened on that network can read the stream through DNS rebinding.
