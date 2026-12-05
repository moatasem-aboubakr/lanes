"""SERVICE layer — business rules shared by all controllers.

Controllers call services; services validate input, enforce permissions,
change models and publish domain events on the application's event bus.
"""
