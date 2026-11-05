from celery import shared_task


@shared_task(name="notifications.send_pending")
def send_pending() -> int:
    return 0
