from django.db import transaction

from ..models import Review


@transaction.atomic
def log_read(read: Review, submission: str) -> Review:
    """Save a new read. One opened form (`submission`) logs one read: posted again it changes the read it logged,
    which keeps the last version of what was filled in; an intentional reread comes from a newly opened form."""
    if submission:
        read.submission = submission
        logged = Review.objects.filter(user=read.user, book=read.book, submission=submission).first()
        if logged:
            read.pk, read.created_at = logged.pk, logged.created_at
    read.save()
    return read
