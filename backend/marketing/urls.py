from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("marketing/offers", views.OfferViewSet, basename="offer")
router.register("marketing/campaigns", views.CampaignViewSet, basename="campaign")
router.register("marketing/posts", views.PostViewSet, basename="post")
router.register("marketing/influencers", views.InfluencerViewSet, basename="influencer")

urlpatterns = [
    path("marketing/overview/", views.OverviewView.as_view()),
    path("marketing/audiences/", views.AudiencesView.as_view()),
    path("marketing/write/", views.WriteView.as_view()),
    path("marketing/images/", views.ImageView.as_view()),
    path("marketing/contacts/", views.ContactsView.as_view()),
    path("marketing/menu-links/", views.MenuLinksView.as_view()),
    path("marketing/email-campaigns/draft/", views.EmailDraftView.as_view()),
    path("marketing/email-dashboard/", views.EmailDashboardView.as_view()),
    path("marketing/email-settings/", views.EmailSettingsView.as_view()),
    path("marketing/suppressions/", views.SuppressionsView.as_view()),
    path("public/click/<str:token>/", views.PublicClickView.as_view()),
    path("public/menu/<str:token>/", views.PublicMenuView.as_view()),
    path("public/unsubscribe/<str:token>/", views.PublicUnsubscribeView.as_view()),
    *router.urls,
]
