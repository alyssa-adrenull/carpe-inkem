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

## 5. Keep a copy of the key

The key is in `/etc/carpeinkem.key`. **If it's lost, nobody can open the calendars again**, and there's no way around that.
Show it with the command below, and keep a copy somewhere other than this server, such as a password manager.
Don't paste it into a chat or an email.

    sudo cat /etc/carpeinkem.key

With [backups](#backups) turned on, the key is inside each backup, so saving the backups' own recovery key is enough.

What this protects, and what it doesn't:

- Someone with only the data folder, `/var/lib/carpeinkem`, or a copy of it, can't read anything in it.
- Someone with the whole server can, because the key is on it. That includes anyone who breaks in, and **snapshots or
  backups of the whole machine** that your hosting company makes. The site needs the key to draw screens and send alerts
  while nobody is signed in.
- If the site ran here before it encrypted things, older backups and snapshots still hold readable copies. Delete the ones
  you don't need.

## 6. Set up the calendar

Open your site and sign in with the password the installer printed. After a quick tour, **Set up my calendar** opens a list that
ticks itself off: your time zone and holidays, linked calendars, your phone, a screen, and sharing. For whoever runs the site it
also has your name and contact email, backups and inviting people. Skip what you don't need. The list stays under **More**.

You can change the password under **Settings**, on the **Account** tab.

## Other people

On the **People** page, under **Settings**, make an invite link and send it to someone. They pick a user name and
password, and get a private calendar with their own linked calendars and screen. There's no
open sign-up. If they forget their password, make them a new password link on the same page. To let people do that for themselves, set up [email](#password-resets-by-email).

Anyone with an account can make a shared calendar on the **Shared** page and invite others by user name.
People decide for themselves whether to join.

You're keeping other people's private data at that point, so keep the server updated and turn on [backups](#backups).

The site has **Terms**, **Privacy** and **Credits** pages that anyone can open. At the bottom of the People page, add your
name and a contact email for them. The email also shows on the welcome page, where people can ask you for an invite. Then read them, since they speak for you. They describe the code as it comes and aren't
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

## Two-step sign-in

Nothing to set up on the server. Anyone can turn it on for themselves on the **Account** page. After that, signing in takes a code from an
authenticator app as well as the password, and so does a link to a new password. Turn it on for the owner's account at least,
since that one can let people in. Screens have their own keys and don't need a code.

The codes depend on the time, so the server's clock has to be right. `timedatectl` should say it's synchronized.

If someone loses their phone, one of the backup codes they saved gets them in. Without those:

- **They're still signed in somewhere:** they can turn it off there, on the Account page, with their password.
- **They're not:** on the **People** page, open "Turn off two-step sign-in" under their name. Make sure it's really them asking.
- **It's you, the owner:** run this on the server. It leaves your password as it is. Use your own user name if you changed it from `owner`.

      cd /opt/carpeinkem/app
      sudo -u carpeinkem CARPEINKEM_DATA=/var/lib/carpeinkem CARPEINKEM_KEY_FILE=/etc/carpeinkem.key ../venv/bin/python -m carpeinkem.accounts owner --two-step-off

## Changing Google events

This is optional. With it, people can connect their Google account in **Settings**, and add, change and delete Google
events from the site. Without it, they can still link a Google calendar with its private link, which is read-only.

Google has no shared key for this, so each site makes its own. It needs a Google account.

**In [Google Cloud](https://console.cloud.google.com/)**, make a project, and then:

1. Search for **Google Calendar API** and press **Enable**.
2. Open **Google Auth Platform** and press **Get started**. The app name is what people see when they connect. For the
   audience, pick **External**.
3. Under **Branding**, add your site's address as the home page, plus its `/privacy` and `/terms` pages, and your domain as
   an authorized domain.
4. Under **Data Access**, add these two scopes. The first one is for the events, also on calendars someone else shared with
   the person, and the second is for the list of calendars to pick from.

       https://www.googleapis.com/auth/calendar.events
       https://www.googleapis.com/auth/calendar.calendarlist.readonly

5. Under **Audience**, press **Publish app**. Don't skip this one: in testing mode, everyone has to connect again every 7 days.
6. Under **Clients**, make a client of the type **Web application**. As an authorized redirect URI, add your site's address
   followed by `/google/back`, such as `https://calendar.example.com/google/back`.

**On your server**, run this. It asks for the client ID and secret, checks them with Google, and saves them only if they work:

    sudo ./deploy/google.sh calendar.example.com

They're kept in `/etc/carpeinkem.env`, which only root can read, and updates leave them there. Don't put them in the
repository. To turn it off: `sudo ./deploy/google.sh off`

### Google's review

Until Google has reviewed your site, people see a "Google hasn't verified this app" warning when they connect, and
[only 100 people can ever connect](https://support.google.com/cloud/answer/15549945). That can be fine for a household. For
more, [ask for the review](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification)
in the **Verification Center**. You need:

- A home page that says what the site is without signing in, and links to the privacy page.
- Your domain, verified in [Search Console](https://search.google.com/search-console) with the same Google account.
- A short unlisted YouTube video, in English, that shows someone connecting, including Google's page with the address bar
  in view, and then adding, changing and deleting an event.
- For each scope, why the site needs it. For example: "People see their Google events on a wall calendar, and add, change
  and delete them from the site, including on calendars that family members share with them. Read-only access or access to
  only the calendars they own doesn't allow that." And: "People pick which of their calendars to show, so the site needs
  the list of names."

## Phone alerts

Nothing to set up. The server has to be able to reach the internet on port 443, which it already does for linked
calendars. The key it signs alerts with is in `accounts.db`, so if you restore a backup, phones keep working. If that
file is lost, everyone has to turn alerts on again.

## Backups

Off until you set them up. Once on, the server sends an encrypted backup to [Backblaze B2](https://www.backblaze.com/cloud-storage)
every night and keeps 30 days of them. Only Carpe Inkem is backed up, nothing else on the server. The first 10 GB of
storage is free, and a calendar site needs far less.

**In Backblaze**, make a bucket:

- Files in the bucket are **private**, and **Object Lock** is off.
- Under **Lifecycle Settings**, choose **Keep only the last version of the file**. Otherwise removed backups stay as hidden copies.

Then add an **application key** that allows access to that bucket only, with **Read and Write** access and no file name prefix.
Backblaze shows it once.

**On the server:**

    sudo carpeinkem-backup setup

It asks for the key, prints a **recovery key**, makes the first backup and tests that it can be restored. Save the recovery key
in a password manager or on paper, away from the server and from Backblaze. Without it, nobody can open the backups
if the server is lost.

The People page shows when the last backup worked. If none works for two days, the owner sees a notice on every page, and gets
an alert on any phone where they turned alerts on. Once a week the server also downloads the newest backup and checks it.

- **See how it's going:** `sudo carpeinkem-backup status`
- **Back up now:** `sudo carpeinkem-backup now`
- **Go back to a backup:** `sudo carpeinkem-backup list`, then `sudo carpeinkem-backup restore CODE`, or leave out the code for
  the newest. It asks before it replaces anything, and moves the current data aside. Things people deleted since that backup come back.
- **The server is gone:** install Carpe Inkem on a new one (steps 1 to 4), run `sudo carpeinkem-backup setup` with a Backblaze key for the same
  bucket, type the recovery key, and say yes to bringing back the newest backup. Everyone's passwords, screens and alerts keep working.
- **Practice for that:** `sudo carpeinkem-backup practice`. See [below](#practice-getting-everything-back).
- **See the recovery key again:** `sudo carpeinkem-backup key`
- **Turn them off:** `sudo carpeinkem-backup off`

### Practice getting everything back

The weekly check uses the keys saved on the server. This one doesn't, so it also shows that the recovery key you saved is right.
The real site keeps running, and its data isn't touched.

1. In Backblaze, add an application key for the backup bucket only, with **Read Only** access. If the server were really gone,
   you'd make a new key too, with Read and Write.
2. Run `sudo carpeinkem-backup practice`. Paste the key, and then the recovery key from where you saved it, not from the server.
3. It downloads the newest backup, unlocks it and starts a copy of the site from it that only the server can reach. Follow
   what it prints to open the copy in your browser. Linked calendars show what they had at the time of the backup, and Google
   calendars that people connected don't show. The copy can't send alerts or emails.
4. Press Enter to remove the copy, and delete the key from step 1 in Backblaze.

If you try a restore on a second server while the first is still running, both send everyone's alerts. Turn one of them off.

## Later

- **Update:** `git pull`, then run step 4 again. Everyone's events, settings and passwords stay. If the new version doesn't
  start, the installer puts the earlier one and its data back.
- **Forgot the owner's password,** and email isn't set up: this prints a new one. Use your own user name if you changed it from `owner`.

      cd /opt/carpeinkem/app
      sudo -u carpeinkem CARPEINKEM_DATA=/var/lib/carpeinkem CARPEINKEM_KEY_FILE=/etc/carpeinkem.key ../venv/bin/python -m carpeinkem.accounts owner

- **Something's wrong:** `sudo journalctl -u carpeinkem -n 50`
- **Back up by hand**, without the [backups](#backups) above: everything is in `/var/lib/carpeinkem`, encrypted. Keep copies of that folder apart from the key. This makes
  one while the site runs, in a new folder such as `/root/calendars`. Layouts you added in `templates` aren't in it.

      cd /opt/carpeinkem/app
      sudo CARPEINKEM_DATA=/var/lib/carpeinkem CARPEINKEM_KEY_FILE=/etc/carpeinkem.key ../venv/bin/python -m carpeinkem.vault copy /root/calendars

- **Restore a copy made by hand, or move it to another server:** install first, then stop the site with `sudo systemctl stop carpeinkem`. Put your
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
