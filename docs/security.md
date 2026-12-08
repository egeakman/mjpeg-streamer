# Security

mjpeg-streamer is made for home and small networks. For the internet, put it behind a reverse proxy such as Caddy or
nginx that handles HTTPS and logins, and keep mjpeg-streamer on `localhost`.

## Defaults

| Protection | Default | Change it with |
|---|---|---|
| Listen address | `localhost`, so other machines cannot connect | `host`, `--host` |
| Host header check | On when every address is loopback. Other host names get HTTP 403. | `allowed_hosts` |
| Viewer limits | 256 in total and 64 per stream. More viewers get HTTP 503. | `max_viewers`, `max_viewers_per_stream` |
| Stalled viewers | Disconnected after 10 s without progress | `write_timeout` |
| Idle connections | Closed after 75 s without a request | |
| Index page | Not embeddable, no referrer, no caching | |
| Streams | Embeddable in pages on other sites | |

## Options

| Option | Library | Command line |
|---|---|---|
| Password | `Server(auth=("user", "password"))` | `--auth user:password` or `MJPEG_STREAMER_AUTH` |
| HTTPS | `Server(ssl_context=context)` | `--tls-cert cert.pem --tls-key key.pem` |
| Accepted host names | `Server(allowed_hosts=["camera.local"])` | |

The password uses HTTP Basic authentication, which browsers, VLC, Home Assistant and OctoPrint support. It travels
readably over plain HTTP, so combine it with HTTPS outside your own network.

## Share streams on your network

Listening on a LAN address or `0.0.0.0` lets anyone who can reach it watch. Also set a password or
`allowed_hosts`, or any web page opened on that network can read the stream through DNS rebinding.
