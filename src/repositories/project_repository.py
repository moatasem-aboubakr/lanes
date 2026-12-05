"""Data access for projects and what belongs to them: memberships, stages and labels."""
from sqlalchemy import func, select, update
from sqlalchemy.orm import selectinload

from extensions import db
from models import Label, Membership, Project, Stage, User
from .base import BaseRepository, flush, is_valid_id

# Every project page checks the caller's membership and most of them show the team.
TEAM = (selectinload(Project.memberships).selectinload(Membership.user),)
# What the board and settings pages show besides the team: the stages with their tasks, and the labels.
BOARD = (selectinload(Project.stages).selectinload(Stage.tasks), selectinload(Project.labels))


class ProjectRepository(BaseRepository[Project]):
    model = Project

    def get(self, project_id: int) -> Project | None:
        """The project with its memberships and their users loaded, or None."""
        return self._get_loaded(project_id, *TEAM)

    def get_with_board(self, project_id: int) -> Project | None:
        """``get`` that also loads the stages with their tasks and the labels."""
        return self._get_loaded(project_id, *TEAM, *BOARD)

    def for_member(self, user: User, include_archived: bool = False) -> list[Project]:
        """``user``'s projects with their teams: active before archived, most recently updated first (the newer
        project first when two were updated at the same moment)."""
        query = select(Project).join(Project.memberships).where(Membership.user_id == user.id)
        if not include_archived:
            query = query.where(Project.is_archived.is_(False))
        query = query.order_by(Project.is_archived, Project.updated_at.desc(), Project.id.desc()).options(*TEAM)
        return list(db.session.scalars(query))

    def lock(self, project: Project) -> None:
        """Hold ``project``'s write lock until the unit of work ends, then read everything afresh.

        The changes that check a rule across a project's rows (task numbers, positions, WIP limits, versions,
        the stages) take this lock first, so concurrent ones run one after another and each one sees what
        the previous one committed (NFR-04). PostgreSQL locks the project row with SELECT ... FOR NO KEY
        UPDATE, which still lets other requests add rows that refer to the project. SQLite has no row locks
        and ignores FOR UPDATE, so there an UPDATE that changes nothing takes the database's write lock.
        Pending changes are written first: none is lost when the session forgets what it read.
        """
        flush()
        if db.engine.dialect.name == "sqlite":
            # Setting updated_at to itself changes nothing, and keeps its onupdate from setting a new time.
            db.session.execute(update(Project).where(Project.id == project.id)
                               .values(updated_at=Project.updated_at)
                               .execution_options(synchronize_session=False))
        else:
            db.session.execute(select(Project.id).where(Project.id == project.id).with_for_update(key_share=True))
        db.session.expire_all()


class MembershipRepository(BaseRepository[Membership]):
    model = Membership

    def get_for(self, project: Project, user_id: int) -> Membership | None:
        """The membership of user ``user_id`` in ``project``, or None."""
        if not is_valid_id(user_id):
            return None
        return db.session.scalar(select(Membership).where(Membership.project_id == project.id,
                                                          Membership.user_id == user_id))

    def project_counts(self) -> dict[int, int]:
        """How many projects each user belongs to, by user id (users without a project are left out)."""
        rows = db.session.execute(select(Membership.user_id, func.count()).group_by(Membership.user_id))
        return {user_id: count for user_id, count in rows}


class StageRepository(BaseRepository[Stage]):
    model = Stage


class LabelRepository(BaseRepository[Label]):
    model = Label
