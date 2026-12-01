"""
The two pages that open without signing in: a signer's, and a phone's. Their
link is the key, so they are not SecuredAPIViews and not part of the facility's
gated package; each checks for itself that the school still has the PDF tools.
"""
