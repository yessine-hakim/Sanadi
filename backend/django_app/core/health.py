from django.db import DatabaseError, connection
from django.http import JsonResponse


def healthz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:  # OperationalError is a subclass
        return JsonResponse({"status": "db_unreachable"}, status=503)
    return JsonResponse({"status": "ok"})
