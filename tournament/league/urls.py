# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.urls import path

from . import api, views_board, views_captain, views_public

urlpatterns = [
    path("league/", views_public.league_home, name="league_home"),
    path("league/teams/", views_public.league_teams, name="league_teams"),
    path("league/my/", views_captain.my, name="league_my"),
    path("league/my/match/<int:match_id>/<slug:action>/", views_captain.match_action, name="league_match_action"),
    path("league/my/reschedule/<int:req_id>/<slug:answer>/", views_captain.reschedule_answer, name="league_reschedule_answer"),
    path("league/claim/<uuid:token>/", views_captain.claim, name="league_claim"),
    path("league/match/<int:match_id>/lobby/", views_captain.lobby_open, name="league_lobby_open"),
    path("league/api/state/", api.state, name="league_api_state"),
    path("league/api/changes/", api.changes, name="league_api_changes"),
    path("league/api/identity/", api.identity, name="league_api_identity"),
    path("league/api/judge/", api.judge, name="league_api_judge"),
    path("league/api/players/", api.board_players, name="league_api_players"),
    path("league/api/roster/import/", api.board_import, name="league_api_roster_import"),
    path("league/api/roster/", api.board_roster, name="league_api_roster"),
    path("league/api/roster/<slug:key>/", api.board_team_roster, name="league_api_team_roster"),
    path("league/board/", views_board.board_page, name="league_board"),
    path("league/board/act/", views_board.board_action, name="league_board_action"),
]
