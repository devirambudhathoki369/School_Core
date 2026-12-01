"""What the phone calls (views/ScanViews.py has the computer's side)."""

from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from main.methods.schoolModules import school_has_module

from ..services import scans
from .throttles import PublicLinkThrottle

CLOSED = {"message": "This link is closed. Open a new one on the computer."}


class PublicScanView(APIView):
    """The link is the only key, and it only adds photos."""

    authentication_classes = ()
    permission_classes = ()
    throttle_classes = (PublicLinkThrottle,)
    parser_classes = (MultiPartParser,)

    def folder(self, token):
        folder, info = scans.find(token)
        if not info["school"] or not school_has_module(info["school"], "pdf_tools", active_school=True):
            raise FileNotFoundError
        return folder, info

    def get(self, request, token):
        try:
            folder, info = self.folder(token)
        except FileNotFoundError:
            return Response(CLOSED, status=status.HTTP_404_NOT_FOUND)
        return Response({"photos": len(scans.photos(folder)), "until": info["until"]})

    def post(self, request, token):
        try:
            folder, _ = self.folder(token)
        except FileNotFoundError:
            return Response(CLOSED, status=status.HTTP_404_NOT_FOUND)
        photo = request.FILES.get("photo")
        if photo is None:
            return Response({"message": "Choose a photo."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            scans.add(folder, photo)
        except ValueError as error:
            return Response({"message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"photos": len(scans.photos(folder))})
