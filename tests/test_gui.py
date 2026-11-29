import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module", autouse=True)
def qt_application_lifetime():
    """Dispose Qt objects before Python tears down C-extension globals."""
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    import shiboken6

    app = QApplication.instance() or QApplication([])
    yield app
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    shiboken6.delete(app)


def test_gui_launches_fleet_and_passes_turn():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import GalacticConquestGUI

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=5, events=False), starting_planets=('A', 'B'))
    window = GalacticConquestGUI(game)
    human_score = next(score for score in game.scores() if score.player_id == 0)
    assert window.empire_name_label.text() == game.player(0).name
    assert window.metric_values["planets"].text() == str(human_score.planets)
    assert window.metric_values["ships"].text() == f"{human_score.ships_on_planets:,}"
    assert window.origin_entry.placeholderText() == "Select source planet"
    assert window.destination_entry.placeholderText() == "Select destination"
    assert not window.watch_battles_action.isChecked()
    assert window.turn_messages_action.isChecked()
    assert not window.random_events_action.isChecked()
    file_actions = [action.text() for action in window.menuBar().actions()[0].menu().actions()]
    assert "New game" in file_actions
    assert "Save…" in file_actions
    source = next(planet for planet in game.planets.values() if planet.owner == 0)
    target = next(planet for planet in game.planets.values() if planet.owner is None)
    target_row = next(
        window.planet_tree.topLevelItem(index)
        for index in range(window.planet_tree.topLevelItemCount())
        if window.planet_tree.topLevelItem(index).text(0) == target.label
    )
    assert [target_row.text(column) for column in range(5)] == [
        target.label,
        "UNKNOWN",
        "?",
        "?",
        "?",
    ]

    window.show()
    app.processEvents()
    for planet in (source, target):
        point = window.map_widget._coordinates(planet).toPoint()
        QTest.mouseClick(window.map_widget, Qt.MouseButton.LeftButton, pos=point)
        app.processEvents()
    expected_travel = game.travel_time(source.label, target.label)
    expected_unit = "turn" if expected_travel == 1 else "turns"
    assert window.travel_time_label.text() == f"Travel time: {expected_travel} {expected_unit}"
    assert not window.map_widget.grab().toImage().isNull()
    window.ship_spin.setValue(1)
    window.launch_fleet()

    assert len(game.fleets) == 1
    assert game.fleets[0].origin == source.label
    assert game.fleets[0].destination == target.label
    assert source.ships == 44
    assert window.map_widget.visible_fleets == (game.fleets[0],)
    assert not window.map_widget.grab().toImage().isNull()

    window.end_player_turn()
    assert window.active_player_id == 1
    assert window.map_widget.visible_fleets == ()
    news = window.message_text.toPlainText()
    assert f"{source.label} → {target.label}" not in news
    window.messages = [f"event {index}" for index in range(5)]
    window._show_messages()
    assert window.message_text.maximumBlockCount() == 3
    assert window.message_text.toPlainText().splitlines() == [
        "> event 2",
        "> event 3",
        "> event 4",
    ]
    window.close()
    app.processEvents()


def test_planet_table_refresh_updates_existing_rows():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import GalacticConquestGUI

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=5, seed=5, events=False)
    , starting_planets=('A', 'B'))
    window = GalacticConquestGUI(game)
    row_count = window.planet_tree.topLevelItemCount()
    home = next(planet for planet in game.planets.values() if planet.owner == 0)
    home_item = next(
        window.planet_tree.topLevelItem(index)
        for index in range(row_count)
        if window.planet_tree.topLevelItem(index).text(0) == home.label
    )
    home.ships += 1

    window.refresh()

    assert window.planet_tree.topLevelItemCount() == row_count
    assert next(
        window.planet_tree.topLevelItem(index)
        for index in range(row_count)
        if window.planet_tree.topLevelItem(index).text(0) == home.label
    ) is home_item
    assert home_item.text(2) == str(home.ships)
    window.close()
    app.processEvents()


def test_initial_planet_table_population_skips_empty_selection_clear(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication, QTreeWidget

    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import GalacticConquestGUI

    app = QApplication.instance() or QApplication([])
    row_counts = []
    clear_selection = QTreeWidget.clearSelection

    def track_clear_selection(tree):
        row_counts.append(tree.topLevelItemCount())
        clear_selection(tree)

    monkeypatch.setattr(QTreeWidget, "clearSelection", track_clear_selection)
    window = GalacticConquestGUI(
        GalacticConquest.new(GameConfig(players=2, planets=4, seed=5), starting_planets=('A', 'B'))
    )

    assert row_counts == []
    window.close()
    app.processEvents()


def test_round_commentary_scrolls_in_the_gui_and_can_be_toggled():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import GalacticConquestGUI

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=5, seed=5, events=False)
    , starting_planets=('A', 'B'))
    window = GalacticConquestGUI(game)

    assert not hasattr(window, "event_chance_slider")

    window.end_player_turn()
    window.end_player_turn()

    assert game.turn == 2
    assert window.news_ticker.message
    assert not window.news_ticker.isHidden()
    offset = window.news_ticker._offset
    window.news_ticker._advance()
    assert window.news_ticker._offset != offset
    screen_width = window.news_ticker.width()
    text_width = window.news_ticker.fontMetrics().horizontalAdvance(
        window.news_ticker.message
    )
    fully_scrolled = screen_width + text_width
    cycle_width = fully_scrolled + 72
    window.news_ticker._offset = fully_scrolled - 2
    window.news_ticker._advance()
    assert window.news_ticker._offset == fully_scrolled
    window.news_ticker._offset = cycle_width - 2
    window.news_ticker._advance()
    assert window.news_ticker._offset == 0

    window.turn_messages_action.setChecked(False)
    assert not game.config.turn_messages
    assert window.news_ticker.isHidden()
    assert not window.news_ticker.message

    window.turn_messages_action.setChecked(True)
    assert game.config.turn_messages
    assert not window.news_ticker.isHidden()

    window.random_events_action.setChecked(True)
    assert game.config.events
    window.random_events_action.setChecked(False)
    assert not game.config.events

    window.close()
    app.processEvents()


def test_computer_player_takes_its_turn_automatically():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import GalacticConquestGUI

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=5, events=False), starting_planets=('A', 'B'))
    game.computer_players = {1: "low"}
    window = GalacticConquestGUI(game)
    computer_home = next(planet for planet in game.planets.values() if planet.owner == 1)

    window.show()
    app.processEvents()
    window.end_player_turn()
    assert window._computer_turn_pending
    assert window._viewer_player_id() == 0
    assert window.empire_name_label.text() == game.player(0).name
    assert not window.game.is_discovered(0, computer_home.label)

    QTest.qWait(450)

    assert not window._computer_turn_pending
    assert game.turn == 2
    assert window._viewer_player_id() == 0
    window.close()
    app.processEvents()


def test_new_game_prompt_supports_mixed_computer_players(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")

    import galactic_conquest.GalacticConquestGui as gui_module
    from galactic_conquest.engine import GameConfig

    integer_answers = iter(((4, True), (8, True), (2, True)))
    assignment_answers = iter(
        (
            ("Human", True),
            ("Computer (Low)", True),
            ("Computer (High)", True),
            ("Human", True),
        )
    )

    class FakeInputDialog:
        @staticmethod
        def getInt(*_args, **_kwargs):
            return next(integer_answers)

        @staticmethod
        def getItem(*_args, **_kwargs):
            return next(assignment_answers)

    monkeypatch.setattr(gui_module, "QInputDialog", FakeInputDialog)
    monkeypatch.setattr(
        gui_module,
        "_prompt_event_settings",
        lambda *_args: (False, 18),
    )

    game = gui_module._prompt_new_game(
        None,
        GameConfig(players=2, planets=4, turns=2),
        {},
    )

    assert game is not None
    assert game.computer_players == {1: "low", 2: "high"}
    assert [player.name for player in game.players] == [
        "Player 1",
        "Computer (Low)",
        "Computer (High)",
        "Player 4",
    ]


def test_new_game_prompt_requires_a_human_player(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")

    import galactic_conquest.GalacticConquestGui as gui_module
    from galactic_conquest.engine import GameConfig

    assignment_answers = iter(
        (("Computer (Low)", True), ("Computer (High)", True))
    )
    warnings = []

    class FakeInputDialog:
        @staticmethod
        def getInt(*_args, **_kwargs):
            return 2, True

        @staticmethod
        def getItem(*_args, **_kwargs):
            return next(assignment_answers)

    class FakeMessageBox:
        @staticmethod
        def warning(*args):
            warnings.append(args)

    monkeypatch.setattr(gui_module, "QInputDialog", FakeInputDialog)
    monkeypatch.setattr(gui_module, "QMessageBox", FakeMessageBox)

    game = gui_module._prompt_new_game(
        None,
        GameConfig(players=2, planets=4, turns=2),
        {},
    )

    assert game is None
    assert warnings


def test_watch_battles_plays_back_arrival_combat(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import Fleet, GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import (
        BattleDialog,
        FinalReportDialog,
        GalacticConquestGUI,
    )

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(GameConfig(players=2, planets=2, turns=5, seed=18, events=False), starting_planets=('A', 'B'))
    source = next(planet for planet in game.planets.values() if planet.owner == 0)
    target = next(planet for planet in game.planets.values() if planet.owner == 1)
    target.ships = 1
    target.production = 0
    target.kill_pct = 0
    target.home = False
    game.fleets = [
        Fleet(
            owner=0,
            origin=source.label,
            destination=target.label,
            ships=10,
            kill_pct=100,
            turns_left=1,
        )
    ]
    window = GalacticConquestGUI(game)
    window.watch_battles_action.setChecked(True)
    reports = []
    final_reports = []
    monkeypatch.setattr(BattleDialog, "exec", lambda self: reports.append(self.report) or 0)
    monkeypatch.setattr(
        FinalReportDialog,
        "exec",
        lambda self: final_reports.append(self) or 0,
    )

    window.end_player_turn()
    window.end_player_turn()

    assert len(reports) == 1
    assert reports[0].planet == target.label
    assert reports[0].attacker_won
    assert game.last_battles == reports
    assert len(final_reports) == 1
    assert final_reports[0].winner_banner.text().startswith("WINNER")
    assert "STRATEGY SNAPSHOT" in final_reports[0].strategy_label.text()
    assert "GALACTIC CONQUEST — FINAL RESULTS" in final_reports[0].report_text.toPlainText()
    window.close()
    app.processEvents()


def test_gui_shows_all_fleets_during_nonplayable_transit_rounds(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import Fleet, GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import FinalReportDialog, GalacticConquestGUI

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(
        GameConfig(players=2, planets=4, turns=1, seed=18, events=False)
    , starting_planets=('A', 'B'))
    targets = [planet for planet in game.planets.values() if planet.owner is None]
    fleets = []
    for player_id, target in enumerate(targets):
        source = next(planet for planet in game.planets.values() if planet.owner == player_id)
        target.ships = 1
        target.production = 0
        target.kill_pct = 0
        target.home = False
        fleet = Fleet(
            owner=player_id,
            origin=source.label,
            destination=target.label,
            ships=10,
            kill_pct=100,
            turns_left=3,
        )
        fleets.append(fleet)
    game.fleets = fleets
    final_reports = []
    monkeypatch.setattr(
        FinalReportDialog,
        "exec",
        lambda self: final_reports.append(self.report_text.toPlainText()) or 0,
    )
    window = GalacticConquestGUI(game)

    window.end_player_turn()
    window.end_player_turn()

    assert game.is_transit_phase()
    assert window.header_label.text().startswith("AUTONOMOUS TRANSIT")
    assert not window.end_turn_button.isEnabled()
    assert window.map_widget.visible_fleets == tuple(fleets)

    window._advance_transit_round()
    assert [fleet.turns_left for fleet in game.fleets] == [1, 1]
    assert window.map_widget.visible_fleets == tuple(fleets)

    window._advance_transit_round()
    assert not game.fleets
    assert all(planet.owner in (0, 1) for planet in targets)
    assert game.is_finished()
    assert len(final_reports) == 1

    window.close()
    app.processEvents()


def test_turn_warning_appears_at_two_turns_and_on_final_turn():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import GalacticConquestGUI

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=4, seed=5, events=False), starting_planets=('A', 'B'))
    window = GalacticConquestGUI(game)

    assert game.turns_remaining() == 4
    assert window.turn_warning_label.isHidden()

    game.turn = 3
    window.refresh()
    assert game.turns_remaining() == 2
    assert window.turn_warning_label.text() == "2 TURNS LEFT"
    assert not window.turn_warning_label.isHidden()

    game.turn = 4
    window.refresh()
    assert game.turns_remaining() == 1
    assert window.turn_warning_label.text() == "FINAL TURN"

    window.close()
    app.processEvents()


def test_battle_dialog_animates_losses_and_displays_winner():
    pytest.importorskip("PySide6.QtWidgets")
    from galactic_conquest.GalacticConquest import (
        BattleExchange,
        BattleReport,
        GameConfig,
        GalacticConquest,
    )
    from galactic_conquest.GalacticConquestGui import BattleDialog
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(GameConfig(players=2, planets=2, turns=5, seed=18), starting_planets=('A', 'B'))
    report = BattleReport(
        planet="B",
        attacker_id=0,
        defender_id=1,
        attackers_initial=4,
        defenders_initial=3,
        attackers_remaining=3,
        defenders_remaining=0,
        attacker_won=True,
        exchanges=(
            BattleExchange(attacker_losses=0, defender_losses=1),
            BattleExchange(attacker_losses=1, defender_losses=1),
            BattleExchange(attacker_losses=0, defender_losses=1),
        ),
    )
    dialog = BattleDialog(game, report, None)
    dialog._timer.stop()

    dialog._advance()
    assert dialog.attacker_bar.value() == 4
    assert dialog.defender_bar.value() == 2
    assert dialog.scene._progress == 0
    orbit_before = dialog.scene._orbit_angle
    dialog.scene._advance_animation()
    assert dialog.scene._progress > 0
    assert dialog.scene._orbit_angle != orbit_before
    dialog.scene._timer.stop()
    dialog._advance()
    assert dialog.attacker_bar.value() == 3
    assert dialog.defender_bar.value() == 1
    dialog._advance()
    assert dialog.attacker_bar.value() == 3
    assert dialog.defender_bar.value() == 0
    assert dialog.result_label.text().startswith("Victory")
    assert dialog.continue_button.text() == "Continue"

    dialog.close()
    app.processEvents()


def test_skipping_battle_animation_still_shows_actual_result():
    pytest.importorskip("PySide6.QtWidgets")
    from galactic_conquest.GalacticConquest import (
        BattleExchange,
        BattleReport,
        GameConfig,
        GalacticConquest,
    )
    from galactic_conquest.GalacticConquestGui import BattleDialog
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(GameConfig(players=2, planets=2, seed=18), starting_planets=('A', 'B'))
    report = BattleReport("B", 0, 1, 10, 5, 3, 0, True, (BattleExchange(0, 5),))
    dialog = BattleDialog(game, report, None)

    dialog.continue_button.click()

    assert dialog.attacker_bar.value() == 3
    assert dialog.defender_bar.value() == 0
    assert dialog.result_label.text().startswith("Victory")
    assert dialog.continue_button.text() == "Continue"
    dialog.close()
    app.processEvents()


def test_computer_owned_planets_are_colored_but_their_details_stay_hidden():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import (
        GalacticConquestGUI,
        PLAYER_COLORS,
    )

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=5, events=False), starting_planets=('A', 'B'))
    game.computer_players = {1: "low"}
    computer_home = next(planet for planet in game.planets.values() if planet.owner == 1)
    captured_planet = next(planet for planet in game.planets.values() if planet.owner is None)
    captured_planet.owner = 1
    window = GalacticConquestGUI(game)

    window.show()
    app.processEvents()
    image = window.map_widget.grab().toImage()
    for planet in (computer_home, captured_planet):
        point = window.map_widget._coordinates(planet).toPoint()
        assert image.pixelColor(point.x() + 7, point.y()).hue() == QColor(
            PLAYER_COLORS[game.player(1).color]
        ).hue()

    assert not game.is_discovered(0, captured_planet.label)
    row = next(
        window.planet_tree.topLevelItem(index)
        for index in range(window.planet_tree.topLevelItemCount())
        if window.planet_tree.topLevelItem(index).text(0) == captured_planet.label
    )
    assert [row.text(column) for column in range(5)] == [
        captured_planet.label,
        "UNKNOWN",
        "?",
        "?",
        "?",
    ]

    window.close()
    app.processEvents()


def test_map_marks_a_known_planet_with_its_current_owners_color(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import (
        FinalReportDialog,
        GalacticConquestGUI,
        PALETTE,
        PLAYER_COLORS,
    )

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(FinalReportDialog, "exec", lambda self: 0)
    game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=5, events=False), starting_planets=('A', 'B'))
    window = GalacticConquestGUI(game)
    home = next(planet for planet in game.planets.values() if planet.owner == 0)
    home.owner = 1
    undiscovered = next(planet for planet in game.planets.values() if planet.owner is None)
    undiscovered.owner = 1

    window.refresh()
    window.show()
    app.processEvents()
    image = window.map_widget.grab().toImage()
    point = window.map_widget._coordinates(home).toPoint()
    pixel = image.pixelColor(point.x() + 7, point.y())
    unknown_point = window.map_widget._coordinates(undiscovered).toPoint()
    unknown_pixel = image.pixelColor(unknown_point.x() + 7, unknown_point.y())

    assert pixel.hue() == QColor(PLAYER_COLORS[game.player(1).color]).hue()
    assert unknown_pixel.hue() == QColor(PLAYER_COLORS[game.player(1).color]).hue()

    window.close()
    app.processEvents()


def test_space_background_has_twinkle_animation():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import GalaxyMapWidget

    app = QApplication.instance() or QApplication([])
    game = GalacticConquest.new(GameConfig(players=2, planets=4, seed=5), starting_planets=('A', 'B'))
    map_widget = GalaxyMapWidget(game)
    map_widget.resize(600, 400)
    map_widget.show()
    app.processEvents()
    phase = map_widget._star_phase

    map_widget._advance_starfield()

    assert map_widget._star_phase != phase
    assert any(star[4] for star in map_widget._stars)
    assert not map_widget.grab().toImage().isNull()
    map_widget.close()
    app.processEvents()


def test_new_game_event_settings_choose_enabled_and_low_medium_high_levels():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QLabel, QSlider

    from galactic_conquest.GalacticConquest import (
        MAX_EVENT_CHANCE,
        MIN_EVENT_CHANCE,
        NORMAL_EVENT_CHANCE,
    )
    from galactic_conquest.GalacticConquestGui import _prompt_event_settings

    app = QApplication.instance() or QApplication([])
    expected_chances = (MIN_EVENT_CHANCE, NORMAL_EVENT_CHANCE, MAX_EVENT_CHANCE)
    for level, expected_chance in enumerate(expected_chances):
        events_enabled = level != 2
        observed_labels = []

        def select_level(level=level, events_enabled=events_enabled):
            dialog = app.activeModalWidget()
            assert isinstance(dialog, QDialog)
            slider = dialog.findChild(QSlider)
            checkbox = dialog.findChild(QCheckBox)
            assert slider is not None and checkbox is not None
            observed_labels.extend(
                label.text() for label in dialog.findChildren(QLabel)
            )
            slider.setValue(level)
            checkbox.setChecked(events_enabled)
            dialog.accept()

        QTimer.singleShot(0, select_level)
        assert _prompt_event_settings(
            None,
            not events_enabled,
            NORMAL_EVENT_CHANCE,
        ) == (events_enabled, expected_chance)
        assert all(
            name in observed_labels for name in ("Low", "Medium", "High")
        )
        assert not any("%" in label for label in observed_labels)


def test_startup_choice_can_start_new_or_load_saved_game(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

    import galactic_conquest.GalacticConquestGui as gui
    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import _choose_startup_game, parse_args

    app = QApplication.instance() or QApplication([])
    args = parse_args(["--seed", "42"])
    int_prompts = []

    def get_int(parent, title, label, value, minimum, maximum):
        int_prompts.append(label)
        if label.startswith("Players"):
            return 4, True
        if label.startswith("Planets"):
            return 12, True
        return 30, True

    monkeypatch.setattr(QInputDialog, "getItem", lambda *args: ("Human", True))
    monkeypatch.setattr(QInputDialog, "getInt", get_int)
    monkeypatch.setattr(gui, "_prompt_event_settings", lambda *_args: (True, 18))

    def choose_button(text):
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QMessageBox)
        button = next(button for button in dialog.buttons() if button.text() == text)
        button.click()

    QTimer.singleShot(0, lambda: choose_button("New game"))
    new_game = _choose_startup_game(args)
    assert new_game is not None
    assert new_game.config == GameConfig(players=4, planets=12, turns=30, seed=42)
    assert any(label.startswith("Players") for label in int_prompts)

    save_path = tmp_path / "saved-game.json"
    saved_game = GalacticConquest.new(GameConfig(players=2, planets=4, turns=9, seed=2), starting_planets=('A', 'B'))
    saved_game.save(save_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(save_path), ""))
    QTimer.singleShot(0, lambda: choose_button("Load existing…"))
    loaded_game = _choose_startup_game(args)
    assert loaded_game is not None
    assert loaded_game.config == saved_game.config


def test_file_menu_new_game_keeps_window_visible_and_prompts_for_players(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QInputDialog

    import galactic_conquest.GalacticConquestGui as gui
    from galactic_conquest.GalacticConquest import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import GalacticConquestGUI

    app = QApplication.instance() or QApplication([])
    window = GalacticConquestGUI(
        GalacticConquest.new(GameConfig(players=2, planets=4, turns=2, seed=5), starting_planets=('A', 'B'))
    )
    window.show()
    app.processEvents()

    file_action = window.menuBar().actions()[0]
    file_menu = file_action.menu()
    QTest.mouseClick(
        window.menuBar(),
        Qt.MouseButton.LeftButton,
        pos=window.menuBar().actionGeometry(file_action).center(),
    )
    app.processEvents()
    assert window.isVisible()
    assert file_menu.isVisible()

    prompts = []

    def get_int(parent, title, label, value, minimum, maximum):
        prompts.append(label)
        return (3 if label.startswith("Players") else 10 if label.startswith("Planets") else 15), True

    monkeypatch.setattr(QInputDialog, "getItem", lambda *args: ("Human", True))
    monkeypatch.setattr(QInputDialog, "getInt", get_int)
    monkeypatch.setattr(gui, "_prompt_event_settings", lambda *_args: (False, 21))
    new_game_action = next(action for action in file_menu.actions() if action.text() == "New game")
    new_game_action.trigger()
    app.processEvents()

    assert window.isVisible()
    assert window.game.config.players == 3
    assert window.game.config.event_chance == 21
    assert not window.game.config.events
    assert any(label.startswith("Players") for label in prompts)
    window.close()
    app.processEvents()


def test_save_load_resumes_current_player_without_repeating_orders(tmp_path, monkeypatch):
    pytest.importorskip('PySide6.QtWidgets')
    from PySide6.QtWidgets import QApplication, QFileDialog
    from galactic_conquest.engine import GameConfig, GalacticConquest
    from galactic_conquest.GalacticConquestGui import GalacticConquestGUI

    app = QApplication.instance() or QApplication([])
    window = GalacticConquestGUI(GalacticConquest.new(
        GameConfig(players=3, planets=6, turns=5, seed=42, events=False), starting_planets=('A', 'B', 'C')))
    window.game.issue_order(0, 'A', 'D', 10)
    window.end_player_turn()
    assert window.active_player_id == 1
    path = tmp_path / 'mid-round.json'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(path), ''))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(path), ''))
    window.save_game()
    window.end_player_turn()
    window.load_game()
    assert window.active_player_id == 1
    assert window.turn_order_index == 1
    assert window.game.planets['A'].ships == 35
    assert len(window.game.fleets) == 1
    window.end_player_turn()
    assert window.active_player_id == 2
    window.end_player_turn()
    assert window.game.turn == 2
    assert window.game.next_player_id == 0
    window.close()
    app.processEvents()
