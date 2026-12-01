from django.urls import path

from ..public.ScanViews import PublicScanView
from ..public.SignViews import PublicSignFileView, PublicSignView
from ..views.JobViews import PdfJobFileView, PdfJobListView, PdfJobView, PdfToolListView
from ..views.ScanViews import PdfScanPhotoView, PdfScanSessionView
from ..views.SignViews import SignRequestFileView, SignRequestView
from ..views.WorkflowViews import PdfWorkflowView

# /pdf-tools + ...
urlpatterns = [
    path("tools", PdfToolListView.as_view(), name="the tools and what this server can run"),
    path("jobs", PdfJobListView.as_view(), name="start a tool, and the last hour's"),
    path("jobs/<str:job>", PdfJobView.as_view(), name="one job"),
    path("jobs/<str:job>/files/<str:name>", PdfJobFileView.as_view(), name="a job's result"),
    path("workflows", PdfWorkflowView.as_view(), name="saved workflows"),
    # scanning with a phone
    path("scans", PdfScanSessionView.as_view(), name="a link for a phone"),
    path("scans/photos/<str:name>", PdfScanPhotoView.as_view(), name="a photo it sent"),
    # asking others to sign
    path("sign-requests", SignRequestView.as_view(), name="documents sent to be signed"),
    path("sign-requests/<str:pk>/<str:which>", SignRequestFileView.as_view(), name="a sent document's file"),
    # without signing in: the link is the key
    path("public/scan/<str:token>", PublicScanView.as_view(), name="the phone's page"),
    path("public/sign/<str:token>", PublicSignView.as_view(), name="a signer's page"),
    path("public/sign/<str:token>/file", PublicSignFileView.as_view(), name="a signer's document"),
]
