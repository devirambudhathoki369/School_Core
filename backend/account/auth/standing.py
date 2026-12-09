"""Is a portal account still part of its school?

A staff member marked departed or retired, a student who has passed out or
dropped out, a record switched off, and the admin of a school the superadmin
switched off all keep their account rows and passwords: the school still needs
the records. Until this rule existed the portal looked only at whether a
Staff, Student or SchoolAdmin row existed, so all of them kept working
sessions, could sign in again, and saw their school's students, ledgers and
guardians' phones while the school's own lists no longer showed them.

The phone app has refused them from the start (mobileapi/auth.still_at_school).
This is the same rule for the portal: a staff member must be employed (on
leave counts as away, as in the app), a student must be running, every record
must be active, and so must its school.
"""

from .UserRole import UserRoles

STAFF_EMPLOYED = 1
STUDENT_RUNNING = 1

# The roles whose account belongs to one school through a person record.
# Superadmins and superusers belong to none; canteen users have their own
# rule (canteen/methods/users.canteen_refusal).
SCHOOL_ROLES = (UserRoles.ROLE_ADMIN, UserRoles.ROLE_STAFF, UserRoles.ROLE_STUDENT)

NOT_AT_SCHOOL = (
    "This account is no longer active at its school. "
    "Please ask the school's office if this is a mistake."
)


def records_in_standing(role, account_id):
    """The person records that tie this account to a school and still count:
    a queryset of SchoolAdmin, Staff or Student rows, or None for a role that
    belongs to no school."""
    from main.models.SchoolAdmin import SchoolAdmin
    from main.models.Staff import Staff
    from main.models.Student import Student

    if role == UserRoles.ROLE_ADMIN:
        return SchoolAdmin.objects.filter(account_id=account_id, is_active=True)
    if role == UserRoles.ROLE_STAFF:
        return Staff.objects.filter(
            account_id=account_id,
            is_active=True,
            status=STAFF_EMPLOYED,
            school__is_active=True,
        )
    if role == UserRoles.ROLE_STUDENT:
        return Student.objects.filter(
            account_id=account_id,
            is_active=True,
            status=STUDENT_RUNNING,
            class_info__school__is_active=True,
        )
    return None


def in_standing(role, account_id):
    """False when an admin, staff or student account no longer belongs to its
    school; True for every other role."""
    records = records_in_standing(role, account_id)
    return True if records is None else records.exists()


def school_ids_in_standing(role, account_id):
    """The schools this account may act for, as a set; None for a role that
    belongs to no school."""
    records = records_in_standing(role, account_id)
    if records is None:
        return None
    if role == UserRoles.ROLE_ADMIN:
        return set(records.values_list("id", flat=True))
    if role == UserRoles.ROLE_STAFF:
        return set(records.values_list("school_id", flat=True))
    return set(records.values_list("class_info__school_id", flat=True))
