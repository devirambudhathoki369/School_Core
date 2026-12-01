from rest_framework.throttling import SimpleRateThrottle


class PublicLinkThrottle(SimpleRateThrottle):
    """The two kinds of link that open without signing in, by address."""

    scope, rate = "pdf_public_link", "120/min"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}
