# Putting it on a server

This is for an Ubuntu or Debian server that's reachable from the internet, such as a small
cloud server. You need a domain or subdomain. Replace `calendar.example.com` with yours, and
`SERVER_IP` with the server's address.

## 1. Point the domain at the server

Where the domain is managed, add an **A record** with the server's IP address. If you add an
AAAA record too, it must be the same server's IPv6 address.

## 2. Get the code

On the server:

    git clone https://github.com/alyssa-adrenull/carpeinkem.git carpeinkem
    cd carpeinkem

## 3. Check the server first

    sudo ./deploy/check.sh calendar.example.com

This changes nothing. It shows whether a web server is already running, whether the domain
points here yet, and whether there's room. If you use a firewall, allow ports 80 and 443.

## 4. Install

    sudo ./deploy/install.sh calendar.example.com

- **No web server yet:** it also installs Caddy, which sets up HTTPS by itself.
- **A web server is already there:** its settings aren't touched. The installer prints what to
  run or add. For nginx you also need `sudo apt install certbot python3-certbot-nginx`.

It makes a password for the site and prints it at the end. It also makes the key that everything people save is
encrypted with.

## Keep a copy of the key

The key is in `/etc/carpeinkem.key`. **If it's lost, nobody can open the calendars again**, and there's no way around that.
Show it with the command below, and keep a copy somewhere other than this server, such as a password manager.
Don't paste it into a chat or an email.

    sudo cat /etc/carpeinkem.key

What this protects, and what it doesn't:

- Someone with only the data folder, `/var/lib/carpeinkem`, or a copy of it, can't read anything in it.
- Someone with the whole server can, because the key is on it. That includes anyone who breaks in, and **snapshots or
  backups of the whole machine** that your hosting company makes. The site needs the key to draw screens and send alerts
  while nobody is signed in.
- If the site ran here before it encrypted things, older backups and snapshots still hold readable copies. Delete the ones
  you don't need.

## 5. Set up the calendar

Open your site, sign in and go to **Screen**. Link your calendars, pick a template, and
choose the country for holidays (it starts as the United States).

## Other people

On the **People** page, make an invite link and send it to someone. They pick a user name and
password, and get a private calendar with their own linked calendars and screen. There's no
open sign-up. If they forget their password, make them a new password link on the same page. To let people do that for themselves, set up [email](#password-resets-by-email).

Anyone with an account can make a shared calendar on the **Shared** page and invite others by user name.
People decide for themselves whether to join.

You're keeping other people's private data at that point, so keep the server updated and backed up.

The site has **Terms**, **Privacy** and **Credits** pages that anyone can open. At the bottom of the People page, add your
name and a contact email for them. Then read them, since they speak for you. They describe the code as it comes and aren't
legal advice. If you change the code, or keep logs or backups in a way they don't mention, edit `terms.html` and
`privacy.html` in `carpeinkem/web`.

## Password resets by email

This is optional, and uses [Postmark](https://postmarkapp.com/), which needs an account. Without it, the site doesn't
mention email at all.

1. In Postmark, add your domain under **Sender Signatures**. It shows two DNS records, a TXT and a CNAME. Add both where
   the domain is managed, next to what's there. Leave the MX records alone, so mail you already get keeps arriving.
2. Once Postmark shows the domain as verified, copy the **Server API token** from your Postmark server's **API Tokens** tab.
3. On your server, run this. It asks for the token, sends you a test email, and saves the token only if that worked:

       sudo ./deploy/email.sh calendar.example.com

4. On the site's **Account** page, add your email address and type in the code it sends. Everyone else does the same for
   theirs, or adds it when they join. "Forgot password?" on the sign-in page only works for a confirmed address.

The token is kept in `/etc/carpeinkem.env`, which only root can read, and updates leave it there. Don't put it in the
repository. If you change the site's address, or the token, run the script again. To turn email off:
`sudo ./deploy/email.sh off`

A new Postmark account can only send to addresses on your own domain until Postmark approves it.

## Phone alerts

Nothing to set up. The server has to be able to reach the internet on port 443, which it already does for linked
calendars. The key it signs alerts with is in `accounts.db`, so if you restore a backup, phones keep working. If that
file is lost, everyone has to turn alerts on again.

## Later

- **Update:** `git pull`, then run step 4 again. Everyone's events, settings and passwords stay. If the new version doesn't
  start, the installer puts the earlier one and its data back.
- **Forgot the owner's password,** and email isn't set up: this prints a new one. Use your own user name if you changed it from `owner`.

      cd /opt/carpeinkem/app
      sudo -u carpeinkem CARPEINKEM_DATA=/var/lib/carpeinkem CARPEINKEM_KEY_FILE=/etc/carpeinkem.key ../venv/bin/python -m carpeinkem.accounts owner

- **Something's wrong:** `sudo journalctl -u carpeinkem -n 50`
- **Back up:** everything is in `/var/lib/carpeinkem`, encrypted. Keep copies of that folder apart from the key. This makes
  one while the site runs, in a new folder such as `/root/calendars`. Layouts you added in `templates` aren't in it.

      cd /opt/carpeinkem/app
      sudo CARPEINKEM_DATA=/var/lib/carpeinkem CARPEINKEM_KEY_FILE=/etc/carpeinkem.key ../venv/bin/python -m carpeinkem.vault copy /root/calendars

- **Restore, or move to another server:** install first, then stop the site with `sudo systemctl stop carpeinkem`. Put your
  copy in place of `/var/lib/carpeinkem` and your key in `/etc/carpeinkem.key`. Then:

      sudo chown -R carpeinkem:carpeinkem /var/lib/carpeinkem
      sudo chown root:carpeinkem /etc/carpeinkem.key && sudo chmod 640 /etc/carpeinkem.key
      sudo systemctl start carpeinkem

- **Change the key**, such as after someone saw it: stop the site, turn the encryption off, remove the old key and install
  again, which makes a new one. Copies made earlier still need the old key.

      sudo systemctl stop carpeinkem
      cd /opt/carpeinkem/app
      sudo -u carpeinkem CARPEINKEM_DATA=/var/lib/carpeinkem CARPEINKEM_KEY_FILE=/etc/carpeinkem.key ../venv/bin/python -m carpeinkem.vault decrypt
      sudo rm /etc/carpeinkem.key

- **Go back to a version from before encryption:** stop the site and run the `decrypt` command above, then install that version.
- **Remove:** `sudo systemctl disable --now carpeinkem`, then take its lines out of the web server's settings.
