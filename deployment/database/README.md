# Database files: Lanes

| File | What it is |
|---|---|
| `schema_postgresql.sql` | The SQL that creates every table and index on PostgreSQL, the production database. Generated from the models in `src/models`. |
| `schema_sqlite.sql` | The same for SQLite, the database of local development and of the tests. |
| `sample_data.json` | Demo content: 4 users, 2 projects and 21 tasks (see [Sample data](#sample-data)). |

The application does not need the `.sql` files: it creates the schema itself. They show the data model as the
database sees it (for reviews and database administrators), and can create a database by hand.

The `flask` commands below run inside `src/`, with the configuration of the database they work on (`DATABASE_URL`,
`APP_ENV`, `SECRET_KEY`; see [`deployment/.env.example`](../.env.example)); the `psql`, `sqlite3` and `docker`
commands run from the repository root.

## Create or upgrade the schema

```bash
flask --app wsgi init-db
```

Creates the missing tables, adds the columns and indexes that existing tables lack, and keeps all data, so it is
safe on every deployment. Production runs it by itself before serving: Gunicorn's `on_starting` hook
(`deployment/gunicorn.conf.py`) creates the schema once in the master process before the workers start, and
`python serve.py` does it before Waitress serves. Development apps create it whenever they start.

To create the tables of an empty database from the SQL instead:

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f deployment/database/schema_postgresql.sql
sqlite3 src/instance/lanes.db < deployment/database/schema_sqlite.sql
```

## Regenerate the schema files

After changing a model, regenerate both files (the first lines of each say so too):

```bash
flask --app wsgi dump-schema --dialect postgresql --output ../deployment/database/schema_postgresql.sql
flask --app wsgi dump-schema --dialect sqlite --output ../deployment/database/schema_sqlite.sql
```

Without `--output` the command prints the SQL. It needs no database: SQLAlchemy (pinned in `requirements.txt`, as
its version shapes the output) compiles the models for the dialect. `tests/test_database_files.py` fails while a
committed file differs from the models, and checks that the file for the test database builds exactly the schema
that `init-db` expects.

## Sample data

```bash
flask --app wsgi load-sample-data                     # deployment/database/sample_data.json
flask --app wsgi load-sample-data path/to/other.json  # a file of your own in the same format
docker compose -f deployment/docker-compose.yml exec web flask --app wsgi load-sample-data   # the Docker stack
```

- Everything is created through the services, as people would create it in the app: permissions, WIP limits and
  validation apply, and the activity log, assignments, invitations and @mentions fill up as they would.
- It only loads into an empty database (one without users) and creates any missing table first; a database that
  already has users is refused with "The database already has users: sample data is only loaded into an empty
  database." If anything in the file is refused, nothing is saved, so a corrected file can be loaded at once.
- Due dates are given in days from the day of loading, so the boards always show overdue tasks, tasks due today
  and upcoming work.
- When it is done it lists the accounts with their roles and the password.

Every sample account has the password **`LanesDemo2026`**:

| Account | Name | Website Relaunch (WEB) | Mobile App MVP (MOB) |
|---|---|---|---|
| `laila@example.com` | Laila Haddad | Owner | Member |
| `omar@example.com` | Omar Farouk | Admin | Owner |
| `sara@example.com` | Sara Nabil | Member | Admin |
| `karim@example.com` | Karim Adel | Viewer | Member |

Laila registers first, so she is also the system administrator. The people are made up and `example.com` is a
domain reserved for examples. **The password is published here: load the sample data for demos and local
evaluation only, never into a database that real users reach.**

What the demo shows: *Website Relaunch* has a Review stage (WIP limit 3) and the labels Content and SEO; WEB-12 is
archived (tick **Archived** in the board's filter bar to see it). *Mobile App MVP* has a QA stage at its WIP limit of 2
and the labels iOS, Android and Backend. Across both: overdue tasks (WEB-5, MOB-5), a task due today (WEB-6),
unassigned tasks, story-point estimates, checklists in every state and comments with @mentions, which
notify the people they name (Karim, a viewer of WEB, included).

### Format of `sample_data.json`

| Key | Content |
|---|---|
| `password` | Every account's password (at least 8 characters with a letter and a digit). |
| `users` | `name` and `email` of each account, registered in this order: the first becomes the system administrator. |
| `projects` | `name`, `key`, `owner` (an e-mail) and `tasks`; optionally `description`, `color` (one of the project colours), `members` (`email` and `role`: `admin`, `member` or `viewer`), `stages` (`name`, optional `wip_limit`; added before the done stage) and `labels` (`name`, `color`; besides Bug, Feature and Design). |
| `tasks` | `title`, `stage` (a stage name) and `created_by` (an e-mail); optionally `description`, `priority` (`low`, `medium`, `high`, `urgent`; default `medium`), `due_in_days` (from the day of loading; none: no due date), `estimate` (1, 2, 3, 5, 8, 13 or 21), `labels` (names), `assignees` (e-mails of members), `checklist` (`title`, optional `done`), `comments` (`author` e-mail, `body`) and `archived`. |

Tasks get their codes in the order of the file: WEB-1, WEB-2, … Each action is done by a person who may do it
(only members, admins and owners create tasks and comment).

## Start over

```bash
flask --app wsgi reset-db --yes        # drops every table and creates them again, empty
flask --app wsgi load-sample-data
```

Without `--yes`, `reset-db` asks first, and without a terminal to answer it deletes nothing.
