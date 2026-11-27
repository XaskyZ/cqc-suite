# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Tester feedback: any signed-in user describes what went wrong; organizers read it in the console."""
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import models
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_POST

STEPS = [
    ("login", "Вход через Telegram"), ("team", "Создание команды"), ("invite", "Приглашение и вступление"),
    ("profile", "Игровой профиль (ID, ник)"), ("rules", "Правила"), ("submit", "Подача команды"),
    ("payment", "Оплата взноса"), ("matches", "Матчи и сетка"), ("other", "Другое"), ("ok", "Всё работает"),
]


class Feedback(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="feedback")
    step = models.CharField("Где возникла проблема", max_length=20, blank=True, choices=STEPS)
    text = models.TextField("Что не так", max_length=2000)
    device = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "arena"
        ordering = ["-created_at"]


class FeedbackForm(forms.ModelForm):
    class Meta:
        model = Feedback
        fields = ["step", "text"]
        labels = {"step": "На каком шаге", "text": "Что произошло и что вы ожидали"}
        widgets = {"text": forms.Textarea(attrs={"rows": 6, "maxlength": 2000, "required": True})}


@login_required
def feedback_page(request):
    form = FeedbackForm(request.POST or None)
    if request.method == "POST":
        recent = Feedback.objects.filter(user=request.user, created_at__gte=timezone.now() - timedelta(hours=1)).count()
        if recent >= 10:
            messages.error(request, "Слишком много сообщений за час. Попробуйте позже.")
        elif form.is_valid():
            item = form.save(commit=False)
            item.user = request.user
            item.device = request.META.get("HTTP_USER_AGENT", "")[:300]
            item.save()
            messages.success(request, "Спасибо, сообщение передано организаторам.")
            return redirect("feedback")
    return render(request, "arena/feedback.html", {"form": form, "mine": Feedback.objects.filter(user=request.user)[:10]})


def console_urls():
    from .console.common import console_view, render_tab

    @console_view
    def index(request):
        items = Feedback.objects.select_related("user", "user__telegram_identity")[:200]
        return render_tab(request, "", "arena/console/feedback.html",
                          {"items": items, "open_count": Feedback.objects.filter(resolved_at__isnull=True).count()},
                          title="Сообщения тестеров")

    @console_view
    @require_POST
    def resolve(request, pk):
        item = get_object_or_404(Feedback, pk=pk)
        op = request.POST.get("op")
        if op not in ("resolve", "reopen"):
            return HttpResponseBadRequest("Недопустимое действие.")
        # idempotent: repeating an action never flips the state back
        if op == "resolve" and not item.resolved_at:
            item.resolved_at = timezone.now()
            item.save(update_fields=["resolved_at"])
        elif op == "reopen" and item.resolved_at:
            item.resolved_at = None
            item.save(update_fields=["resolved_at"])
        return redirect("console_feedback")

    return [path("console/feedback/", index, name="console_feedback"),
            path("console/feedback/<int:pk>/resolve/", resolve, name="console_feedback_resolve")]
