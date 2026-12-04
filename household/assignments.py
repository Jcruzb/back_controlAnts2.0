from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import AssignmentNotice, TelegramAccount, Task


def queue_assignment(task, actor, previous):
    if previous == task.assignee_id:
        return
    if task.accepted_at:
        task.accepted_at = None
        task.save(update_fields=["accepted_at"])
    notices = AssignmentNotice.objects.filter(task=task)
    if task.assignee_id != actor.pk and task.state != Task.State.DONE:
        account = TelegramAccount.objects.filter(user_id=task.assignee_id, family=task.family,
                                                 chat_id__isnull=False).first()
        if account:
            AssignmentNotice.objects.update_or_create(task=task, defaults={
                "account": account, "assigned_by": actor, "retry_at": timezone.now(), "failures": 0})
            return
    notices.delete()


def deliver_assignments(bot):
    from .telegram import TelegramUnavailable
    pending = AssignmentNotice.objects.filter(retry_at__lte=timezone.now()).order_by("retry_at")
    for pk in list(pending.values_list("pk", flat=True)[:10]):
        with transaction.atomic():
            notice = pending.select_for_update(of=("self",), skip_locked=True).select_related(
                "account__user__profile", "task", "assigned_by").filter(pk=pk).first()
            if not notice:
                continue
            account, task = notice.account, notice.task
            if (account.chat_id and account.user.is_active and account.user_id == task.assignee_id
                    and account.family_id == task.family_id == account.user.profile.family_id
                    and task.state != Task.State.DONE):
                actor = notice.assigned_by.get_full_name() or notice.assigned_by.username
                try:
                    bot.call("sendMessage", chat_id=account.chat_id,
                             text=f"{actor} te ha asignado la tarea #{task.pk}: {task.title}",
                             reply_markup={"keyboard": [[f"Me encargo #{task.pk}", f"Elegir tarea #{task.pk} · Cambiar responsable"],
                                                       ["Menú"]], "resize_keyboard": True})
                except TelegramUnavailable as exc:
                    if exc.retryable:
                        notice.failures += 1
                        notice.retry_at = timezone.now() + timedelta(seconds=max(exc.retry_after,
                            min(3600, 15 * 2 ** min(notice.failures, 8))))
                        notice.save(update_fields=["failures", "retry_at"])
                        continue
            notice.delete()
