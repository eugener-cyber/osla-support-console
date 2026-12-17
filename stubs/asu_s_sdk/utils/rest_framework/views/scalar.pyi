# asu-s-sdk 0.3.19: asu_s_sdk/utils/rest_framework/views/scalar.py
from django.http import HttpRequest, HttpResponse

def scalar_viewer(request: HttpRequest) -> HttpResponse: ...
