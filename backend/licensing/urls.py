from django.urls import path

from .views import school, superadmin

# Ids travel in the body or the query string, as everywhere else in this API
# (main/test_endpoint_security walks every route as written).
urlpatterns = [
    # the provider (superadmin)
    path("catalog", superadmin.CatalogView.as_view()),
    path("plans", superadmin.PlansView.as_view()),  # POST add, PUT {id} edit, DELETE ?id=
    path("addon-prices", superadmin.AddonPricesView.as_view()),
    path("schools", superadmin.SchoolsView.as_view()),  # GET, or ?school= for one
    path("quote", superadmin.QuoteView.as_view()),
    path("subscriptions", superadmin.SubscriptionsView.as_view()),  # POST add, PUT {id} edit
    path("subscriptions/cancel", superadmin.CancelSubscriptionView.as_view()),  # POST {id, reason}
    path("payments", superadmin.PaymentsView.as_view()),  # POST {subscription, amount, ...}
    path("payments/void", superadmin.VoidPaymentView.as_view()),  # POST {id, reason}
    path("requests", superadmin.RequestsView.as_view()),
    path("requests/decline", superadmin.DeclineRequestView.as_view()),  # POST {id, answer}
    # the school (its admin)
    path("mine", school.MyPlanView.as_view()),
    path("mine/requests", school.MyRequestsView.as_view()),  # POST ask
    path("mine/requests/withdraw", school.WithdrawRequestView.as_view()),  # POST {id}
]
