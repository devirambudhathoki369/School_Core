from urllib.parse import quote

from django.http import FileResponse
from rest_framework import status
from rest_framework.response import Response

from account.throttles import AuthenticatedUserThrottle

from ..engine import registry, workflow
from ..engine.errors import ToolError
from ..services import engines, jobs
from .BaseViews import JobStartThrottle, PdfToolsView, check_files, tool_for_request

TYPES = {
    "pdf": "application/pdf", "zip": "application/zip", "jpg": "image/jpeg", "png": "image/png", "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8", "doc": "application/msword", "ppt": "application/vnd.ms-powerpoint",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def send(path, name):
    """A file to be saved, never opened by the browser as a page of this site."""
    ext = name.rsplit(".", 1)[-1].lower()
    response = FileResponse(open(path, "rb"), content_type=TYPES.get(ext, "application/octet-stream"))
    plain = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "")
    response["Content-Disposition"] = f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"
    response["Cache-Control"] = "no-store, private"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


class PdfToolListView(PdfToolsView):
    def get(self, request):
        return Response(engines.catalog())


class PdfJobListView(PdfToolsView):
    throttle_classes = (AuthenticatedUserThrottle, JobStartThrottle)

    def get(self, request):
        """The caller's own jobs of the last hour, newest first."""
        found = [jobs.describe(folder, info) for folder, info in jobs.mine(self.owner(request))]
        for job in found:
            job.pop("data", None)
        return Response({"jobs": sorted(found, key=lambda j: -j["created_at"])[:50]})

    def post(self, request):
        spec = tool_for_request(request.data.get("tool"))
        lacking = engines.missing(spec)
        if lacking:
            return self.refuse(f"{spec['title']} needs {' and '.join(lacking)}, which this server does not have yet.", status.HTTP_503_SERVICE_UNAVAILABLE)
        options = registry.clean_options(spec, self.json_part(request, "options", {}))
        if spec["code"] == "workflow":
            workflow.check(options["steps"])
        files = request.FILES.getlist("files")
        assets = request.FILES.getlist("assets")
        check_files(spec, files)
        if len(assets) > spec["assets"]:
            raise ToolError("That is too many pictures.")
        for asset in assets:
            if asset.size > 8 * 1024 * 1024:
                raise ToolError(f"{asset.name} is larger than 8 MB.")
        if spec["code"] == "html_to_pdf" and not files and not options.get("url"):
            raise ToolError("Enter the address of a web page, or choose an HTML file.")
        try:
            info = jobs.start(self.owner(request), self.school_id(request), spec["code"], options, files, assets)
        except jobs.Busy as error:
            return self.refuse(str(error), status.HTTP_429_TOO_MANY_REQUESTS)
        except jobs.Full as error:
            return self.refuse(str(error), status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"job": info["job"], "status": "queued"}, status=status.HTTP_202_ACCEPTED)


class PdfJobView(PdfToolsView):
    def get(self, request, job):
        return Response(jobs.describe(*jobs.find(job, self.owner(request))))

    def delete(self, request, job):
        jobs.remove(job, self.owner(request))
        return Response({"message": "Deleted."})


class PdfJobFileView(PdfToolsView):
    def get(self, request, job, name):
        folder, info = jobs.find(job, self.owner(request))
        return send(*jobs.result_path(folder, info, name))
