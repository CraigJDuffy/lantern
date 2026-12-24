# The server

Lantern reads your films over WebDAV. Any server will do that answers range requests, so that the TV can jump to the middle of a film; practically all do.

| Server | |
|---|---|
| put.io | `https://webdav.put.io`, with your login there |
| rclone | shares a folder, or any cloud storage that rclone knows, see below |
| Apache | see below |
| a NAS, nginx, Caddy and others | switch WebDAV on there and use its address |

Only Apache and put.io have been tried with Lantern.

## Servers with a login

The TV's player can't log in to a server, and it can't follow one that sends it on to another address, as put.io does. Lantern's [helper](HELPER.md) does both for it: by itself on a rooted TV, otherwise the one on a computer.

Without any helper Lantern still shows the library, but to play something the server has to hand out its files without a login. Do that only in your own network, and so that nothing can be changed or deleted.

## rclone

```bash
rclone serve webdav /path/to/media --addr :8080 --user me --pass SECRET
```

In Lantern: `http://COMPUTER_ADDRESS:8080`. Add `--read-only` if nothing should ever be deleted from the TV.

## Apache

Needs the modules `dav`, `dav_fs` and `auth_basic`.

```apache
DavLockDB "/var/lock/dav"
<Directory "/srv/media">
    Dav On
    AuthType Basic
    AuthName "Media"
    AuthUserFile "/etc/apache2/lantern.users"
    <LimitExcept OPTIONS>
        Require valid-user
    </LimitExcept>
</Directory>
```

Make the login with

```bash
htpasswd -c /etc/apache2/lantern.users me
```

If nothing should ever be deleted from the TV, put this in the place of the three lines with `LimitExcept`:

```apache
    <Limit GET OPTIONS PROPFIND>
        Require valid-user
    </Limit>
    <LimitExcept GET OPTIONS PROPFIND>
        Require all denied
    </LimitExcept>
```

## If Lantern can't reach the server

* Is the address right, with `http://` or `https://` and the port? Try it in the browser of a computer.
* A certificate that you made yourself is refused. Use `http` at home, or a real certificate.
* An app that is installed on the TV may read from any server; that is so on webOS 25, the only version Lantern was tried on. If another version is stricter, or if you open Lantern in the browser of a computer, the server has to let web pages in (CORS). It has to say this with every answer, and answer the question `OPTIONS` without a login:

  ```
  Access-Control-Allow-Origin: *
  Access-Control-Allow-Methods: GET, HEAD, OPTIONS, PROPFIND, DELETE
  Access-Control-Allow-Headers: Authorization, Depth, Content-Type, Range
  ```

  rclone does it with `--allow-origin "*"`, Apache with the modules `headers` and `rewrite` and these lines:

  ```apache
  Header always set Access-Control-Allow-Origin "*"
  Header always set Access-Control-Allow-Methods "GET, HEAD, OPTIONS, PROPFIND, DELETE"
  Header always set Access-Control-Allow-Headers "Authorization, Depth, Content-Type, Range"
  RewriteEngine On
  RewriteCond %{REQUEST_METHOD} OPTIONS
  RewriteRule ^ - [R=204,L]
  ```

  `*` means any web page may ask. It still needs your login to get an answer.
