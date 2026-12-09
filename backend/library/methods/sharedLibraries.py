"""Which libraries a school's lending desk may lend from.

Its own, always. And, when the school borrows a library (its preferences say
`uses_shared_library`), those whose owning school named it in the library's
`shared_to`. The owner gives that; the borrowing school cannot take it for
itself, so a school that only switches `uses_shared_library` on reaches no
other school's books.
"""

from django.db.models import Q

from main.models.SchoolAdmin import SchoolAdmin

from ..models.Library import Library


def usable_libraries(school_id):
    """The Library queryset the school may lend from (none for no school)."""
    if not str(school_id or "").isdigit():
        return Library.objects.none()
    own = Q(school=school_id)
    borrows = (
        SchoolAdmin.objects.filter(id=school_id)
        .values_list("preferences__uses_shared_library", flat=True)
        .first()
    )
    if borrows is True:
        own |= Q(preferences__shared_to=str(school_id))
    return Library.objects.filter(own)
