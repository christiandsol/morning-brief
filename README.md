# Morning brief

Your iPhone sends today's calendar and reminders to a private GitHub repo, which
adds the weather, five reads and a music pick, and emails you.

Type every password and token below straight into GitHub or your phone. Never
put one in a file here or paste one into a chat.

## 1. Preview it on your computer

```
pip install -r requirements.txt pytest
pytest
python brief.py --preview sample.json    # then open preview.html
```

## 2. Create the repo

Create a **private** GitHub repo called `morning-brief`, then from this folder:

```
git init -b main
git add .
git commit -m "Step 1"
git remote add origin https://github.com/YOUR_USERNAME/morning-brief.git
git push -u origin main
```

Check that `.github/workflows/brief.yml` made it. The branch must be `main`.

## 3. Let it send email

1. Create a Gmail app password at https://myaccount.google.com/apppasswords
   (your Google account needs 2-Step Verification on).
2. In the repo, open **Settings > Secrets and variables > Actions** and add:
   - `GMAIL_ADDRESS`: your Gmail address
   - `GMAIL_APP_PASSWORD`: the app password
   - `GEMINI_API_KEY`: a free key from https://aistudio.google.com/apikey, on a
     project with no billing account
   - `YOUTUBE_API_KEY`: a free key with the YouTube Data API v3 enabled (optional;
     without it there's no daily video)
   - `BRIEF_TO`: optional, if the brief should go to another address

**Test:** open **Actions > Morning brief > Run workflow**. You should get an
email with the weather, reads, music and a note that your phone didn't check in.

## 4. Create a token for your phone

On GitHub, go to **Settings > Developer settings > Fine-grained tokens** and
create one with:

- **Repository access:** only `morning-brief`
- **Permissions:** Contents, read and write
- **Expiration:** as long as you're comfortable with. Set a reminder to renew it.

The token will be stored in your Shortcut, so don't share that Shortcut.

## 5. Build the Shortcut

In the Shortcuts app, create one called "Morning Brief" with these actions.
Menu wording varies a little between iOS versions.

1. **Find Calendar Events** where Start Date *is today*
2. **Repeat with Each** (the calendar events). Inside it, add a **Text** action:
   `[Start Date]|[End Date]|[Calendar]|[Title]`
   - Each bracket is the *Repeat Item* variable, set to that property.
   - For both dates, set the date format to **ISO 8601** and include the time.
3. **Combine Text**: *Repeat Results*, with New Lines. Rename the result `Events`.
4. **Find Reminders** where *Is Completed* is off
5. **Repeat with Each** (the reminders), with a **Text** action:
   `[Due Date]|[List]|[Title]`, using the same date format
6. **Combine Text**: these *Repeat Results*, with New Lines. Rename it `Reminders`.
7. **Get Contents of URL**
   - URL: `https://api.github.com/repos/YOUR_USERNAME/morning-brief/dispatches`
   - Method: **POST**
   - Headers:
     - `Authorization`: `Bearer YOUR_TOKEN`
     - `Accept`: `application/vnd.github+json`
   - Request body: **JSON**
     - `event_type` (Text): `morning`
     - `client_payload` (Dictionary), containing
       - `events` (Text): the `Events` variable
       - `reminders` (Text): the `Reminders` variable

**Optional, your Good Week score.** Turn on automatic iCloud copies in the Good
Week app first. Then, just before *Get Contents of URL*, add:

1. **Get File from Folder**: pick the folder you chose in the app, with the path
   `good-week-score.json`. Turn off *Error If Not Found*.
2. **Get Text from Input**: the file.

In `client_payload`, add `score` (Text): that text. Only numbers are sent. The
line is left out if the score is missing or more than two days old.

**Test:** run it and allow access when asked. The full brief should arrive
within a couple of minutes. You get one a day; to resend while testing, delete
`state.json` from the repo.

## 6. Schedule it

In **Shortcuts > Automation**, add a **Time of Day** automation for 7:58 AM,
daily, set to **Run Immediately**, that runs "Morning Brief".

**Test this with the phone locked.** Set it for two minutes from now, delete
`state.json`, lock the phone and wait. If it only works unlocked, that's the
thing to fix before step 2.

## 7. Tune the reads

Sources, slots and models are in `reading.yaml`; your favorite
writers and music are in `config.yaml`. Check every feed with:

```
python reads.py --check-feeds
```

- Video channels are listed by @handle under `video`. Only videos of at least
  `min_minutes` are ever picked.
- What you've been sent is kept in `history.json`, so nothing repeats. Deleting
  it resets that.
- **Run workflow** picks fresh reads each time and doesn't touch the history.
- Paywall labels go by source, because feeds don't say which articles are locked.
- For book suggestions, the ISBN comes from Open Library, never from Gemini.
- Gemini gets the article listings, your taste and what you've been sent
  recently. It never gets your calendar or reminders.

## If something goes wrong

| What you see | Likely cause |
|---|---|
| 401 or 404 in the Shortcut | Wrong token, username or repo name |
| 422 in the Shortcut | `client_payload` isn't a Dictionary, or `event_type` is missing |
| "Item(s) couldn't be read" in the email | Dates in the Shortcut aren't ISO 8601 |
| "Gemini wasn't available" in the email | Open the run's `python brief.py` step. 429 is the free limit; 403 is the key; "no GEMINI_API_KEY" means the secret is missing |
| Red run in Actions, at login | Gmail app password or address is wrong |
| Email with no calendar at about 8:20 | The phone didn't run; this is the backup |
