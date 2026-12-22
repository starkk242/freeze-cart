"""Features, training, activation and serving for the return-risk model."""

import logging
import uuid
from functools import lru_cache
from pathlib import Path

import joblib
from django.conf import settings
from django.db import transaction
from django.db.models import F, Window
from django.db.models.functions import Rank
from django.utils import timezone
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

from config.errors import DomainError

from . import cleaning
from .models import HistoricalOrder, ModelVersion, PredictionLog

logger = logging.getLogger(__name__)

FEATURES = ["is_stool", "has_extra", "channel_app", "channel_web", "hour", "prior_orders"]


def feature_row(sku, extra_code, channel, created_at, prior_orders):
    """The only definition of the features, so training and serving cannot differ.

    created_at must be in UTC; the values are in FEATURES order.
    """
    return [
        int(sku == "stool"),
        int(bool(extra_code)),
        int(channel == "app"),
        int(channel == "web"),
        created_at.hour,
        prior_orders,
    ]


def training_data():
    # RANK() - 1 is the number of rows with a strictly earlier created_at:
    # orders at the same instant share a rank, so they do not count each other.
    rows = (
        HistoricalOrder.objects.annotate(
            prior_orders=Window(Rank(), partition_by=F("email"), order_by="created_at") - 1
        )
        .order_by("order_id")  # the split depends on row order, so fix it
        .values_list("sku", "extra_code", "channel", "created_at", "prior_orders", "returned")
    )
    # ponytail: the training set is held in memory; sample or fit out of core
    # when it no longer fits.
    X, y = [], []
    for *inputs, returned in rows.iterator():
        X.append(feature_row(*inputs))
        y.append(returned)
    return X, y


def train(min_auc):
    """Save a new version, and activate it if it passes the gate.

    Raises not_enough_data if the history cannot be split and stratified.
    """
    X, y = training_data()
    try:
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=0, stratify=y
        )
    except ValueError as exc:
        raise DomainError("not_enough_data") from exc
    if len(set(y_train)) < 2 or len(set(y_test)) < 2:
        # Stratifying a very rare class can leave one side without it: no AUC.
        raise DomainError("not_enough_data")
    model = LogisticRegression(max_iter=1000, random_state=0).fit(X_train, y_train)
    baseline = DummyClassifier(strategy="most_frequent").fit(X_train, y_train)
    metrics = {
        "rows": len(X),
        "trainRows": len(X_train),
        "holdoutAccuracy": float(model.score(X_test, y_test)),
        "baselineAccuracy": float(baseline.score(X_test, y_test)),
        "holdoutAuc": float(roc_auc_score(y_test, model.predict_proba(X_test)[:, 1])),
        "features": FEATURES,
    }

    version = f"{timezone.now():%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
    artifact_path = f"return-risk/{version}/model.joblib"
    target = Path(settings.MODEL_DIR, artifact_path)
    target.parent.mkdir(parents=True)
    joblib.dump(model, target)
    # The artifact exists before the row that points to it.
    saved = ModelVersion.objects.create(
        version=version, metrics=metrics, artifact_path=artifact_path
    )
    if metrics["holdoutAuc"] >= min_auc:
        activate(saved)
    return saved


@transaction.atomic
def activate(version):
    # Lock every version so concurrent activations take turns; the partial
    # unique constraint guarantees at most one active row regardless.
    list(ModelVersion.objects.select_for_update().order_by("id"))
    ModelVersion.objects.filter(is_active=True).update(is_active=False)
    version.is_active = True
    version.save(update_fields=["is_active"])
    transaction.on_commit(lambda: logger.info("model %s activated", version.version))


def activate_by_name(name):
    version = ModelVersion.objects.filter(version=name).first()
    if version is None:
        raise DomainError("not_found")
    open_artifact(version)  # never switch to a version that cannot serve
    activate(version)


def active_version():
    return ModelVersion.objects.filter(is_active=True).first()


@lru_cache(maxsize=2)
def load_model(path):
    # Safe to cache for the life of the process: a version's artifact never changes.
    return joblib.load(path)


def open_artifact(version):
    try:
        return load_model(Path(settings.MODEL_DIR, version.artifact_path))
    except Exception:  # missing, truncated, or pickled by an incompatible release
        logger.exception("cannot load the artifact of version %s", version.version)
        raise DomainError("model_unavailable") from None


def predict_return_risk(email, sku, extra_code, channel, created_at):
    """Raw request values -> PredictionLog (already saved)."""
    email = cleaning.clean_email(email)
    try:
        sku = cleaning.clean_sku(sku)
    except DomainError:
        raise DomainError("unknown_item") from None
    extra_code = cleaning.clean_extra(extra_code or "", sku)
    channel = cleaning.clean_channel(channel)
    created_at = cleaning.clean_date(created_at)

    # Read on every request: this is what makes a new version live without a restart.
    version = active_version()
    if version is None:
        raise DomainError("model_not_trained")
    model = open_artifact(version)

    prior_orders = HistoricalOrder.objects.filter(email=email, created_at__lt=created_at).count()
    row = feature_row(sku, extra_code, channel, created_at, prior_orders)
    probability = round(float(model.predict_proba([row])[0][1]), 3)
    return PredictionLog.objects.create(
        model_version=version,
        features=dict(zip(FEATURES, row, strict=True)),
        probability=probability,
    )
