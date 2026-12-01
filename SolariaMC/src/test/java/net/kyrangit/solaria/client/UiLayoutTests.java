package net.kyrangit.solaria.client;

import net.kyrangit.solaria.client.ui.UiLayoutMetrics;
import net.kyrangit.solaria.client.ui.UiLayoutMetrics.MenuLayout;
import net.kyrangit.solaria.client.ui.UiLayoutMetrics.QuizLayout;
import net.kyrangit.solaria.client.ui.UiLayoutMetrics.Rect;
import net.kyrangit.solaria.client.ui.UiLayoutMetrics.ScannerLayout;
import net.kyrangit.solaria.client.ui.UiLayoutMetrics.TrainingHudLayout;

import java.util.ArrayList;
import java.util.List;

/**
 * Headless responsive layout verification across 1280×720, 1366×768, and 1920×1080 at GUI
 * scales 1–4. Confirms panels stay centred, inside screen bounds, tightly fitted, and free
 * of clipped or overlapping buttons/wells.
 */
public final class UiLayoutTests {
	private static int assertions;

	public static void main(String[] args) {
		int[][] resolutions = {{1280, 720}, {1366, 768}, {1920, 1080}};
		for (int[] res : resolutions) {
			for (int scale = 1; scale <= 4; scale++) {
				int w = (int) Math.ceil(res[0] / (double) scale);
				int h = (int) Math.ceil(res[1] / (double) scale);
				String tag = res[0] + "x" + res[1] + "@scale" + scale + " (" + w + "x" + h + ")";
				verifyQuizModes(w, h, tag);
				verifyScanner(w, h, tag);
				verifyMenus(w, h, tag);
				verifyTrainingHud(w, h, tag);
			}
		}

		// Explicit dead-space check on large 1920x1080 scale 2 (960x540).
		QuizLayout large = QuizLayout.compute(960, 540, 2, 4, false, false, 0, false);
		check(large.panel().height() < (int) (540 * 0.65),
			"large screen quiz panel avoids empty bottom void: height=" + large.panel().height());

		System.out.println("UI layout check (synthetic): " + assertions + " assertions passed.");
	}

	private static void verifyQuizModes(int w, int h, String tag) {
		verifyQuiz(w, h, 3, 4, false, false, 0, false, tag + " mcq");
		verifyQuiz(w, h, 2, 4, false, true, 1, false, tag + " mcq-fb");
		verifyQuiz(w, h, 2, 2, false, false, 0, false, tag + " tf");
		verifyQuiz(w, h, 2, 2, false, true, 1, false, tag + " tf-fb");
		verifyQuiz(w, h, 2, 4, false, false, 2, false, tag + " order");
		verifyQuiz(w, h, 2, 4, false, true, 1, false, tag + " order-fb");
		verifyQuiz(w, h, 2, 4, true, false, 2, false, tag + " match");
		verifyQuiz(w, h, 2, 4, true, true, 1, false, tag + " match-fb");
		verifyQuiz(w, h, 1, -1, false, false, 2, true, tag + " result");
		verifyQuiz(w, h, 1, -1, false, false, 1, false, tag + " waiting");
	}

	private static void verifyQuiz(
		int w, int h, int promptLines, int choices, boolean match, boolean feedback, int footerCount, boolean result, String label
	) {
		QuizLayout l = QuizLayout.compute(w, h, promptLines, choices, match, feedback, footerCount, result);
		checkCenteredBounds(l.panel(), w, h, label);
		checkInside(l.panel(), l.closeButton(), 12, 12, label + " close");
		checkInside(l.panel(), l.headerChip(), 24, 10, label + " headerChip");

		List<Rect> boxes = new ArrayList<>();
		boxes.add(l.closeButton());
		boxes.add(l.headerChip());
		if (l.progressBar() != null) {
			checkInside(l.panel(), l.progressBar(), 30, 4, label + " progressBar");
			checkInside(l.panel(), l.difficultyChip(), 24, 10, label + " diffChip");
			checkInside(l.panel(), l.scoreChip(), 24, 10, label + " scoreChip");
			boxes.add(l.progressBar());
			boxes.add(l.difficultyChip());
			boxes.add(l.scoreChip());
		}
		if (l.questionWell() != null) {
			checkInside(l.panel(), l.questionWell(), 40, 20, label + " questionWell");
			boxes.add(l.questionWell());
		}
		for (Rect r : l.leftButtons()) {
			checkInside(l.panel(), r, 16, 12, label + " leftBtn");
			boxes.add(r);
		}
		for (Rect r : l.choiceButtons()) {
			checkInside(l.panel(), r, 16, 12, label + " choiceBtn");
			boxes.add(r);
		}
		if (l.feedbackWell() != null) {
			checkInside(l.panel(), l.feedbackWell(), 40, 18, label + " feedbackWell");
			boxes.add(l.feedbackWell());
		}
		for (Rect r : l.footerButtons()) {
			checkInside(l.panel(), r, 32, 14, label + " footerBtn");
			boxes.add(r);
		}
		checkNoOverlaps(boxes, label);
	}

	private static void verifyScanner(int w, int h, String tag) {
		boolean[][] modes = {{false, false}, {true, false}, {true, true}, {false, true}};
		for (boolean[] mode : modes) {
			boolean scannerMock = mode[0];
			boolean resultMock = mode[1];
			String modeTag = tag + " scanner(mock=" + scannerMock + "," + resultMock + ")";
			ScannerLayout l = (!scannerMock && !resultMock)
				? ScannerLayout.compute(w, h)
				: ScannerLayout.compute(w, h, scannerMock, resultMock);
			checkCenteredBounds(l.panel(), w, h, modeTag);
			checkInside(l.panel(), l.closeButton(), 12, 12, modeTag + " close");
			checkInside(l.panel(), l.headerChip(), 24, 10, modeTag + " chip");

			List<Rect> outer = new ArrayList<>();
			outer.add(l.closeButton());
			outer.add(l.headerChip());
			for (Rect r : l.stageChips()) {
				checkInside(l.panel(), r, 24, 10, modeTag + " stageChip");
				outer.add(r);
			}
			if (scannerMock) {
				check(l.mockBanner() != null, modeTag + " mockBanner present");
				checkInside(l.panel(), l.mockBanner(), 60, 11, modeTag + " mockBanner");
				outer.add(l.mockBanner());
			} else {
				check(l.mockBanner() == null, modeTag + " mockBanner hidden");
			}
			checkInside(l.panel(), l.viewport(), 60, 40, modeTag + " viewport");
			checkInside(l.panel(), l.infoWell(), 60, 28, modeTag + " infoWell");
			checkInside(l.infoWell(), l.studentChip(), 24, 10, modeTag + " studentChip");
			checkInside(l.infoWell(), l.teacherChip(), 24, 10, modeTag + " teacherChip");
			checkInside(l.infoWell(), l.confidenceBar(), 40, 4, modeTag + " confBar");
			List<Rect> inner = new ArrayList<>();
			inner.add(l.studentChip());
			inner.add(l.teacherChip());
			inner.add(l.confidenceBar());
			if (resultMock) {
				check(l.resultMockBanner() != null, modeTag + " resultMockBanner present");
				checkInside(l.infoWell(), l.resultMockBanner(), 40, 10, modeTag + " resultMockBanner");
				inner.add(l.resultMockBanner());
			} else {
				check(l.resultMockBanner() == null, modeTag + " resultMockBanner hidden");
			}
			checkNoOverlaps(inner, modeTag + " infoWell inner");
			outer.add(l.viewport());
			outer.add(l.infoWell());
			for (Rect r : l.actionButtons()) {
				checkInside(l.panel(), r, 40, 14, modeTag + " actionBtn");
				outer.add(r);
			}
			checkNoOverlaps(outer, modeTag);
		}
	}

	private static void verifyMenus(int w, int h, String tag) {
		MenuLayout main = MenuLayout.computeMain(w, h);
		checkCenteredBounds(main.panel(), w, h, tag + " menuMain");
		List<Rect> mainBoxes = new ArrayList<>();
		mainBoxes.add(main.closeButton());
		mainBoxes.add(main.headerChip());
		mainBoxes.add(main.subtitleWell());
		for (Rect r : main.buttons()) {
			checkInside(main.panel(), r, 40, 14, tag + " menuMain btn");
			mainBoxes.add(r);
		}
		checkNoOverlaps(mainBoxes, tag + " menuMain");

		MenuLayout picker = MenuLayout.computePicker(w, h, 10);
		checkCenteredBounds(picker.panel(), w, h, tag + " menuPicker");
		List<Rect> pickerBoxes = new ArrayList<>();
		pickerBoxes.add(picker.closeButton());
		pickerBoxes.add(picker.headerChip());
		pickerBoxes.add(picker.subtitleWell());
		for (Rect r : picker.buttons()) {
			checkInside(picker.panel(), r, 40, 14, tag + " menuPicker btn");
			pickerBoxes.add(r);
		}
		checkNoOverlaps(pickerBoxes, tag + " menuPicker");
	}

	private static void verifyTrainingHud(int w, int h, String tag) {
		for (boolean running : new boolean[]{true, false}) {
			TrainingHudLayout base = TrainingHudLayout.compute(w, h, running, false);
			TrainingHudLayout withEffects = TrainingHudLayout.compute(w, h, running, true);
			for (TrainingHudLayout hud : new TrainingHudLayout[]{base, withEffects}) {
				Rect p = hud.panel();
				check(p.x() >= 4 && p.right() <= w - 4, tag + " trainingHud horizontal bounds");
				check(p.y() >= 4 && p.bottom() <= h - 4, tag + " trainingHud vertical bounds");
				check(p.right() == w - 6, tag + " trainingHud top-right aligned");
				check(p.width() >= 156 && p.width() <= 184, tag + " trainingHud compact width=" + p.width());
				check(p.height() == (running ? 34 : 24), tag + " trainingHud compact height=" + p.height());
				check(p.bottom() <= (h / 2) - 10, tag + " trainingHud clears center crosshair");
				check(p.bottom() <= h - 42, tag + " trainingHud clears hotbar");
				if (running) {
					check(hud.progressBar() != null, tag + " trainingHud progressBar present");
					checkInside(p, hud.progressBar(), 100, 4, tag + " trainingHud progressBar");
				} else {
					check(hud.progressBar() == null, tag + " trainingHud progressBar omitted when not running");
				}
			}
			check(withEffects.panel().y() > base.panel().y(), tag + " trainingHud offsets below active potion icons");
		}
	}

	private static void checkCenteredBounds(Rect panel, int w, int h, String label) {
		check(panel.x() >= 4 && panel.right() <= w - 4, label + " horizontal screen bounds");
		check(panel.y() >= 4 && panel.bottom() <= h - 4, label + " vertical screen bounds");
		check(Math.abs((panel.x() + panel.right()) - w) <= 2, label + " horizontally centred");
		check(Math.abs((panel.y() + panel.bottom()) - h) <= 2, label + " vertically centred");
	}

	private static void checkInside(Rect parent, Rect child, int minW, int minH, String label) {
		check(parent.contains(child), label + " contained inside parent " + parent + " vs " + child);
		check(child.width() >= minW && child.height() >= minH, label + " usable size " + child);
	}

	private static void checkNoOverlaps(List<Rect> rects, String label) {
		for (int i = 0; i < rects.size(); i++) {
			for (int j = i + 1; j < rects.size(); j++) {
				check(!rects.get(i).intersects(rects.get(j)),
					label + " overlap between " + rects.get(i) + " and " + rects.get(j));
			}
		}
	}

	private static void check(boolean condition, String message) {
		if (!condition) {
			throw new AssertionError("UI layout check failed: " + message);
		}
		assertions++;
	}
}
