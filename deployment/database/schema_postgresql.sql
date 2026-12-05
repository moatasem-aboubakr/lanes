-- Lanes database schema for PostgreSQL, generated from the models in src/models. Do not edit it by hand:
-- after changing a model, regenerate it from the src/ folder with
--   flask --app wsgi dump-schema --dialect postgresql --output ../deployment/database/schema_postgresql.sql
-- The application creates the same schema itself: flask --app wsgi init-db (see deployment/database/README.md).

CREATE TABLE users (
    id SERIAL NOT NULL,
    name VARCHAR(80) NOT NULL,
    email VARCHAR(120) NOT NULL,
    password_hash VARCHAR(256) NOT NULL,
    avatar_color VARCHAR(7) NOT NULL,
    is_admin BOOLEAN NOT NULL,
    is_active_account BOOLEAN NOT NULL,
    last_login_at TIMESTAMP WITHOUT TIME ZONE,
    failed_login_count INTEGER NOT NULL,
    locked_until TIMESTAMP WITHOUT TIME ZONE,
    session_version INTEGER DEFAULT '1' NOT NULL,
    muted_notifications JSON,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE TABLE projects (
    id SERIAL NOT NULL,
    name VARCHAR(80) NOT NULL,
    key VARCHAR(6) NOT NULL,
    description TEXT,
    color VARCHAR(7) NOT NULL,
    owner_id INTEGER NOT NULL,
    is_archived BOOLEAN NOT NULL,
    task_counter INTEGER NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(owner_id) REFERENCES users (id)
);

CREATE TABLE activity_logs (
    id SERIAL NOT NULL,
    project_id INTEGER NOT NULL,
    actor_id INTEGER NOT NULL,
    action VARCHAR(40) NOT NULL,
    entity_type VARCHAR(20) NOT NULL,
    entity_id INTEGER,
    summary VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(project_id) REFERENCES projects (id),
    FOREIGN KEY(actor_id) REFERENCES users (id)
);

CREATE INDEX ix_activity_logs_action ON activity_logs (action);

CREATE INDEX ix_activity_logs_created_at ON activity_logs (created_at);

CREATE INDEX ix_activity_logs_project_id ON activity_logs (project_id);

CREATE TABLE labels (
    id SERIAL NOT NULL,
    project_id INTEGER NOT NULL,
    name VARCHAR(24) NOT NULL,
    color VARCHAR(7) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_label_name UNIQUE (project_id, name),
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_labels_project_id ON labels (project_id);

CREATE TABLE memberships (
    id SERIAL NOT NULL,
    project_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    role VARCHAR(10) NOT NULL,
    joined_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_membership UNIQUE (project_id, user_id),
    FOREIGN KEY(project_id) REFERENCES projects (id),
    FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_memberships_project_id ON memberships (project_id);

CREATE INDEX ix_memberships_user_id ON memberships (user_id);

CREATE TABLE stages (
    id SERIAL NOT NULL,
    project_id INTEGER NOT NULL,
    name VARCHAR(40) NOT NULL,
    position INTEGER NOT NULL,
    wip_limit INTEGER,
    is_done BOOLEAN NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(project_id) REFERENCES projects (id)
);

CREATE INDEX ix_stages_project_id ON stages (project_id);

CREATE UNIQUE INDEX uq_stages_one_done ON stages (project_id) WHERE is_done IS true;

CREATE UNIQUE INDEX uq_stages_project_name ON stages (project_id, lower(name));

CREATE TABLE tasks (
    id SERIAL NOT NULL,
    project_id INTEGER NOT NULL,
    stage_id INTEGER NOT NULL,
    number INTEGER NOT NULL,
    title VARCHAR(140) NOT NULL,
    description TEXT,
    priority VARCHAR(10) NOT NULL,
    due_date DATE,
    estimate INTEGER,
    position INTEGER NOT NULL,
    is_archived BOOLEAN NOT NULL,
    completed_at TIMESTAMP WITHOUT TIME ZONE,
    created_by_id INTEGER NOT NULL,
    version INTEGER DEFAULT '1' NOT NULL,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(project_id) REFERENCES projects (id),
    FOREIGN KEY(stage_id) REFERENCES stages (id),
    FOREIGN KEY(created_by_id) REFERENCES users (id)
);

CREATE INDEX ix_tasks_project_id ON tasks (project_id);

CREATE INDEX ix_tasks_stage_id ON tasks (stage_id);

CREATE UNIQUE INDEX uq_tasks_project_number ON tasks (project_id, number);

CREATE TABLE comments (
    id SERIAL NOT NULL,
    task_id INTEGER NOT NULL,
    author_id INTEGER NOT NULL,
    body TEXT NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    edited_at TIMESTAMP WITHOUT TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(task_id) REFERENCES tasks (id),
    FOREIGN KEY(author_id) REFERENCES users (id)
);

CREATE INDEX ix_comments_task_id ON comments (task_id);

CREATE TABLE notifications (
    id SERIAL NOT NULL,
    user_id INTEGER NOT NULL,
    actor_id INTEGER,
    project_id INTEGER,
    task_id INTEGER,
    kind VARCHAR(20) NOT NULL,
    message VARCHAR(255) NOT NULL,
    is_read BOOLEAN NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id),
    FOREIGN KEY(actor_id) REFERENCES users (id),
    FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE,
    FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE
);

CREATE INDEX ix_notifications_is_read ON notifications (is_read);

CREATE INDEX ix_notifications_user_id ON notifications (user_id);

CREATE UNIQUE INDEX uq_notifications_one_reminder ON notifications (user_id, task_id) WHERE kind = 'due_soon';

CREATE TABLE subtasks (
    id SERIAL NOT NULL,
    task_id INTEGER NOT NULL,
    title VARCHAR(140) NOT NULL,
    is_done BOOLEAN NOT NULL,
    position INTEGER NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(task_id) REFERENCES tasks (id)
);

CREATE INDEX ix_subtasks_task_id ON subtasks (task_id);

CREATE TABLE task_assignees (
    task_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    PRIMARY KEY (task_id, user_id),
    FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE,
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE task_labels (
    task_id INTEGER NOT NULL,
    label_id INTEGER NOT NULL,
    PRIMARY KEY (task_id, label_id),
    FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE,
    FOREIGN KEY(label_id) REFERENCES labels (id) ON DELETE CASCADE
);
