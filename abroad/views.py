"""Portal pages. Every application lookup goes through get_application(), which uses
visible_applications(), so a record outside the user's scope is a 404, not a 403."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import workflow
from .forms import (
    AdvisorForm,
    CertificateForm,
    LedgerEntryForm,
    RecommendationForm,
    StartApplicationForm,
)
from .forms_dynamic import (
    applicable,
    build_form,
    is_complete,
    readable_answers,
    response_for,
    to_json,
)
from .ledger import SIGN, LedgerError, balance, post_entry, with_balance
from .models import (
    Application,
    InsuranceCertificate,
    Questionnaire,
    QuestionnaireResponse,
    RiskFlag,
)
from .permissions import (
    ADVISOR,
    EA_ADMIN,
    RISK_OFFICER,
    STUDENT,
    can_view_certificate,
    can_view_ledger,
    has_role,
    is_owner,
    role_required,
    visible_applications,
)

Status = Application.Status
OPEN_FLAGS = Prefetch(
    "risk_flags", queryset=RiskFlag.objects.filter(resolved_at__isnull=True), to_attr="open_flags"
)


def get_application(request, pk):
    applications = visible_applications(request.user).select_related(
        "program", "student", "advisor"
    )
    return get_object_or_404(applications, pk=pk)


def get_own_open_application(request, pk):
    """For student edits: the application must be theirs and still open."""
    application = get_application(request, pk)
    if not is_owner(request.user, application):
        raise PermissionDenied
    if application.status not in workflow.OPEN_STATUSES:
        raise PermissionDenied
    return application


@login_required
def home(request):
    pages = {
        EA_ADMIN: "staff_dashboard",
        RISK_OFFICER: "risk_dashboard",
        ADVISOR: "advisees",
        STUDENT: "my_applications",
    }
    for role, page in pages.items():
        if has_role(request.user, role):
            return redirect(page)
    return render(request, "abroad/no_role.html")


# --- Students ---


@role_required(STUDENT)
def my_applications(request):
    own = visible_applications(request.user).filter(student=request.user)
    applications = with_balance(own).select_related("program").prefetch_related(OPEN_FLAGS)
    return render(request, "abroad/my_applications.html", {"applications": applications})


@role_required(STUDENT)
def start_application(request):
    form = StartApplicationForm(request.POST or None, student=request.user)
    if request.method == "POST" and form.is_valid():
        application, _ = Application.objects.get_or_create(
            student=request.user, program=form.cleaned_data["program"]
        )
        messages.success(request, "Application started. Follow the steps below to finish it.")
        return redirect("application_detail", application.pk)
    return render(request, "abroad/start_application.html", {"form": form})


def can_answer(application, response):
    """Answers are locked once staff are reviewing them, unless something is missing."""
    if application.status in (Status.DRAFT, Status.SUBMITTED):
        return True
    return application.status in workflow.OPEN_STATUSES and not is_complete(response)


@login_required
def questionnaire(request, pk, questionnaire_pk):
    application = get_own_open_application(request, pk)
    active = Questionnaire.objects.filter(pk=questionnaire_pk, active=True)
    matching = applicable(application.program.program_type, active)
    if not matching:
        raise Http404
    current = matching[0]
    response = response_for(application, current)
    if not can_answer(application, response):
        messages.error(request, "Your answers are locked while staff review your application.")
        return redirect("application_detail", pk)
    form = build_form(current.schema)(
        request.POST if request.method == "POST" else None,
        initial=response.answers if response else None,
    )
    if request.method == "POST" and form.is_valid():
        QuestionnaireResponse.objects.update_or_create(
            application=application,
            questionnaire=current,
            defaults={"answers": to_json(form.cleaned_data)},
        )
        messages.success(request, f"{current.name} saved.")
        return redirect("application_detail", pk)
    context = {"application": application, "questionnaire": current, "form": form}
    return render(request, "abroad/questionnaire.html", context)


@login_required
def upload_certificate(request, pk):
    application = get_own_open_application(request, pk)
    form = CertificateForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        certificate = form.save(commit=False)
        certificate.application = application
        certificate.save()
        problem = certificate.coverage_problem(application.program)
        if problem:
            messages.warning(
                request,
                f"Certificate saved, but it does not cover your whole trip. {problem} "
                "Ask your insurance company to change the dates, then upload the new certificate.",
            )
        else:
            messages.success(request, "Certificate uploaded. Staff will verify it.")
        return redirect("application_detail", pk)
    context = {"application": application, "form": form}
    return render(request, "abroad/upload_certificate.html", context)


# --- Application pages shared by all roles ---


@login_required
def application_detail(request, pk):
    application = get_application(request, pk)
    user = request.user
    owner = is_owner(user, application)
    active = Questionnaire.objects.filter(active=True)
    forms_status = []
    for item in applicable(application.program.program_type, active):
        response = response_for(application, item)
        forms_status.append(
            {
                "questionnaire": item,
                "response": response,
                "complete": is_complete(response),
                "editable": owner and can_answer(application, response),
                "answers": readable_answers(response) if response else [],
            }
        )
    certificate = application.current_certificate
    show_ledger = can_view_ledger(user, application)
    context = {
        "application": application,
        "owner": owner,
        "is_open": application.status in workflow.OPEN_STATUSES,
        "forms_status": forms_status,
        "certificate": certificate,
        "coverage_problem": certificate.coverage_problem(application.program)
        if certificate
        else "",
        "show_certificate": can_view_certificate(user, application),
        "open_flags": application.risk_flags.filter(resolved_at__isnull=True),
        "show_ledger": show_ledger,
        "balance": balance(application) if show_ledger else None,
        "missing": workflow.missing_for_submission(application)
        if application.status == Status.DRAFT
        else [],
        "transitions": [
            (status.value, TRANSITION_LABELS[(application.status, status)])
            for status in workflow.available_transitions(application, user)
            if status != Status.WITHDRAWN
        ],
        "can_withdraw": Status.WITHDRAWN in workflow.available_transitions(application, user),
        "recommendations": workflow.recommendations(application)
        if not owner
        else [],
        "recommendation_form": RecommendationForm()
        if workflow.can_recommend(application, user)
        else None,
        "advisor_form": AdvisorForm(initial={"advisor": application.advisor})
        if has_role(user, EA_ADMIN)
        else None,
    }
    return render(request, "abroad/application_detail.html", context)


TRANSITION_LABELS = {
    (Status.DRAFT, Status.SUBMITTED): "Submit application",
    (Status.SUBMITTED, Status.UNDER_REVIEW): "Start review",
    (Status.UNDER_REVIEW, Status.APPROVED): "Approve",
    (Status.UNDER_REVIEW, Status.SUBMITTED): "Return to student for changes",
    (Status.APPROVED, Status.COMPLETED): "Mark as completed",
}


@require_POST
@login_required
def change_status(request, pk):
    application = get_application(request, pk)
    try:
        workflow.transition(application, request.POST.get("new_status", ""), request.user)
    except workflow.InvalidTransition as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Status is now {application.get_status_display()}.")
    return redirect("application_detail", pk)


@login_required
def certificate_file(request, pk, certificate_pk):
    application = get_application(request, pk)
    if not can_view_certificate(request.user, application):
        raise PermissionDenied
    certificate = get_object_or_404(application.certificates, pk=certificate_pk)
    try:
        stream = certificate.file.open("rb")
    except FileNotFoundError as error:
        raise Http404 from error
    return FileResponse(
        stream,
        as_attachment=True,
        filename=f"insurance-application-{pk}.pdf",
        content_type="application/pdf",
    )


@login_required
def ledger(request, pk):
    application = get_application(request, pk)
    if not can_view_ledger(request.user, application):
        raise PermissionDenied
    rows, running = [], 0
    for entry in application.ledger_entries.all():
        effect = SIGN[entry.kind] * entry.amount_cents
        running += effect
        rows.append({"entry": entry, "effect": effect, "running": running})
    context = {"application": application, "rows": rows, "balance": balance(application)}
    return render(request, "abroad/ledger.html", context)


# --- Advisors ---


@role_required(ADVISOR)
def advisees(request):
    applications = (
        visible_applications(request.user)
        .filter(advisor=request.user)
        .select_related("program", "student")
        .prefetch_related(OPEN_FLAGS)
    )
    return render(request, "abroad/advisees.html", {"applications": applications})


@require_POST
@role_required(ADVISOR)
def recommend(request, pk):
    application = get_application(request, pk)
    form = RecommendationForm(request.POST)
    if form.is_valid():
        workflow.recommend(application, request.user, **form.cleaned_data)
        messages.success(request, "Recommendation sent to the Education Abroad office.")
    else:
        messages.error(request, "Choose a recommendation and write a short note.")
    return redirect("application_detail", pk)


# --- EA Admins ---


@role_required(EA_ADMIN)
def staff_dashboard(request):
    applications = visible_applications(request.user)
    by_status = dict(
        applications.order_by().values_list("status").annotate(total=Count("id"))
    )
    by_kind = dict(
        RiskFlag.objects.filter(resolved_at__isnull=True)
        .order_by()
        .values_list("kind")
        .annotate(total=Count("id"))
    )
    balances = with_balance(applications).values_list("balance_cents", flat=True)
    context = {
        "by_status": [(s.value, s.label, by_status.get(s.value, 0)) for s in Status],
        "by_kind": [(k.label, by_kind.get(k.value, 0)) for k in RiskFlag.Kind],
        "total_owed": sum(b for b in balances if b > 0),
        "total_credit": -sum(b for b in balances if b < 0),
        "paid_in_full": sum(1 for b in balances if b == 0),
    }
    return render(request, "abroad/staff_dashboard.html", context)


@role_required(EA_ADMIN, RISK_OFFICER)
def staff_applications(request):
    applications = visible_applications(request.user)
    status = request.GET.get("status", "")
    if status in Status.values:
        applications = applications.filter(status=status)
    rows = (
        with_balance(applications)
        .select_related("program", "student")
        .prefetch_related(OPEN_FLAGS)
        .order_by("id")
    )
    page = Paginator(rows, 25).get_page(request.GET.get("page"))
    context = {"page": page, "status": status, "statuses": Status.choices}
    return render(request, "abroad/staff_applications.html", context)


@role_required(EA_ADMIN)
def post_ledger_entry(request, pk):
    application = get_application(request, pk)
    form = LedgerEntryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            post_entry(application, data["kind"], data["amount"], request.user, data["memo"])
        except LedgerError as error:
            form.add_error("amount", str(error))
        else:
            messages.success(request, "Ledger entry posted.")
            return redirect("ledger", pk)
    context = {"application": application, "form": form, "balance": balance(application)}
    return render(request, "abroad/post_ledger_entry.html", context)


@require_POST
@role_required(EA_ADMIN)
def assign_advisor(request, pk):
    application = get_application(request, pk)
    form = AdvisorForm(request.POST)
    if form.is_valid():
        workflow.assign_advisor(application, form.cleaned_data["advisor"], request.user)
        messages.success(request, "Advisor updated.")
    else:
        messages.error(request, "Choose an advisor from the list.")
    return redirect("application_detail", pk)


# --- Risk Officers ---


@role_required(RISK_OFFICER)
def risk_dashboard(request):
    kind = request.GET.get("kind", "")
    flags = RiskFlag.objects.filter(resolved_at__isnull=True)
    if kind in RiskFlag.Kind.values:
        flags = flags.filter(kind=kind)
    flags = flags.select_related("application__student", "application__program")
    unverified = (
        InsuranceCertificate.objects.filter(
            verified_at__isnull=True, application__status__in=workflow.OPEN_STATUSES
        )
        .select_related("application__student", "application__program")
        .prefetch_related("application__certificates")
        .order_by("uploaded_at")
    )
    # Superseded uploads do not need verification.
    to_verify = [c for c in unverified if c.application.current_certificate == c]
    for certificate in to_verify:
        certificate.problem = certificate.coverage_problem(certificate.application.program)
    context = {
        "flags": flags,
        "kind": kind,
        "kinds": RiskFlag.Kind.choices,
        "to_verify": to_verify,
    }
    return render(request, "abroad/risk_dashboard.html", context)


@require_POST
@role_required(RISK_OFFICER)
def verify_certificate(request, pk):
    certificate = get_object_or_404(InsuranceCertificate, pk=pk)
    try:
        workflow.verify_certificate(certificate, request.user)
    except ValueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Certificate verified.")
    return redirect("risk_dashboard")


@require_POST
@role_required(RISK_OFFICER)
def resolve_flag(request, pk):
    flag = get_object_or_404(RiskFlag, pk=pk)
    try:
        workflow.resolve_flag(flag, request.user, request.POST.get("note"))
    except ValueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Flag resolved.")
    return redirect("risk_dashboard")
