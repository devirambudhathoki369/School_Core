"""Scan to PDF, the computer's side: a link for a phone, and the photos it sent (the phone's is public/ScanViews.py)."""

from rest_framework import status
from rest_framework.response import Response

from ..services import jobs, scans
from .BaseViews import PdfToolsView
from .JobViews import send


class PdfScanSessionView(PdfToolsView):
    def post(self, request):
        try:
            token, until = scans.open_session(self.owner(request), self.school_id(request))
        except jobs.Full as error:
            return self.refuse(str(error), status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"token": token, "until": until})

    def get(self, request):
        folder, info = scans.find(request.query_params.get("token") or "", self.owner(request))
        return Response({"photos": scans.photos(folder), "until": info["until"]})

    def delete(self, request):
        scans.close(request.query_params.get("token") or "", self.owner(request))
        return Response({"message": "Closed."})


class PdfScanPhotoView(PdfToolsView):
    def get(self, request, name):
        folder, _ = scans.find(request.query_params.get("token") or "", self.owner(request))
        if name not in scans.photos(folder):
            raise FileNotFoundError
        return send(folder / name, name)
