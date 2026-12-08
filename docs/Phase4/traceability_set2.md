# Phase 4 Traceability - Set 2 (Moatasem Elgharbawy)

| FR | Feature | Files | Tests | Status |
|---|---|---|---|---|
| FR-04 | Project management (create, edit, archive, delete) | src/controllers/project_controller.py, src/services/project_service.py, src/views/projects/new.html, src/views/projects/settings.html | tests/test_projects.py | Done |
| FR-05 | Team membership (add, re-role, remove members) | src/controllers/project_controller.py, src/services/project_service.py, src/views/projects/settings.html | tests/test_projects.py | Done |
| FR-06 | Role-based access control | src/services/permissions.py, src/controllers/navigation.py | tests/test_ui_permissions.py, tests/test_security.py | Done |
| FR-07 | Customisable Kanban stages | src/services/stage_service.py, src/models/project.py, src/controllers/project_controller.py | tests/test_projects.py, tests/test_board.py | Done |
