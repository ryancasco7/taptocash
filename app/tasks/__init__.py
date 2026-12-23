"""Celery integration factory bound to the Flask application context."""

from celery import Celery, Task


def init_celery(app) -> Celery:
    class FlaskTask(Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery = Celery(app.import_name, task_cls=FlaskTask)
    celery.conf.update(
        broker_url=app.config.get("CELERY_BROKER_URL"),
        result_backend=app.config.get("CELERY_RESULT_BACKEND"),
        timezone="Asia/Manila",
        enable_utc=True,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        beat_schedule={
            "expire-clickerbots-every-5m": {
                "task": "app.tasks.jobs.expire_bots_task",
                "schedule": 300.0,
            },
            "run-active-clickerbots-every-60s": {
                "task": "app.tasks.jobs.run_all_active_bots_task",
                "schedule": 60.0,
            },
        },
    )
    celery.set_default()
    app.extensions["celery"] = celery
    return celery
