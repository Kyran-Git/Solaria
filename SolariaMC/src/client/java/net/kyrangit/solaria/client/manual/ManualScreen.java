package net.kyrangit.solaria.client.manual;

import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.TreeSet;
import net.kyrangit.solaria.blueprint.AstronomyClass;
import net.kyrangit.solaria.client.ScannerClientBridge;
import net.kyrangit.solaria.client.SolariaClient;
import net.kyrangit.solaria.client.training.ClientTrainingState;
import net.kyrangit.solaria.client.ui.SolariaButton;
import net.kyrangit.solaria.client.ui.SolariaUiKit;
import net.kyrangit.solaria.client.ui.UiLayoutMetrics;
import net.kyrangit.solaria.intro.StarChart;
import net.kyrangit.solaria.manual.ManualCatalog;
import net.kyrangit.solaria.manual.ManualStateModel;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.Tooltip;
import net.minecraft.client.gui.components.events.GuiEventListener;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.input.KeyEvent;
import net.minecraft.client.input.MouseButtonEvent;
import net.minecraft.client.multiplayer.PlayerInfo;
import net.minecraft.network.chat.Component;
import net.minecraft.util.FormattedCharSequence;
import org.lwjgl.glfw.GLFW;

/**
 * In-game 3-tab Solaria Manual built with {@link SolariaUiKit} and {@link UiLayoutMetrics.ManualLayout}.
 *
 * <p>Surfaces guided progression steps, quick world tips, student actions, and (for teachers)
 * classroom controls without requiring students to memorize slash commands.
 */
public final class ManualScreen extends Screen {
	private static final long OPEN_ANIM_NANOS = 160_000_000L;
	private static final long COMMAND_DEBOUNCE_NANOS = 300_000_000L;
	private static final long FEEDBACK_DURATION_NANOS = 3_500_000_000L;
	private static final int LINE_HEIGHT = 10;

	public enum ManualTab {
		HOW_TO_PLAY,
		COMMANDS,
		TEACHER
	}

	private enum ModalKind {
		BODY_PICKER,
		PLAYER_PICKER,
		CONFIRM
	}

	private record CommandRowSlot(
		ManualCatalog.Entry entry,
		ManualStateModel.ButtonState state,
		SolariaButton button,
		int baseY,
		int height,
		int buttonOffsetY,
		List<FormattedCharSequence> descLines,
		String clippedCommand
	) {
	}

	private record PlayerRowSlot(
		String argValue,
		SolariaButton button,
		int baseY,
		int height
	) {
	}

	private final Screen parent;
	private final long openedAtNanos = System.nanoTime();

	private ManualTab activeTab = ManualTab.HOW_TO_PLAY;
	private ManualStateModel.Snapshot snapshot;
	private UiLayoutMetrics.ManualLayout layout;

	// Main tab scrolling & command rows
	private int scrollOffset;
	private int contentHeight;
	private boolean draggingScrollbar;
	private int scrollbarGrabOffset;
	private final List<CommandRowSlot> commandRows = new ArrayList<>();

	// Modal state (pickers & confirmations)
	private ModalKind modalKind;
	private ManualCatalog.Entry modalEntry;
	private String modalSelectedArg;
	private int modalScrollOffset;
	private int modalContentHeight;
	private boolean draggingModalScrollbar;
	private int modalScrollbarGrabOffset;
	private UiLayoutMetrics.Rect modalListViewport;
	private UiLayoutMetrics.Rect modalScrollbarTrack;
	private final List<PlayerRowSlot> modalPlayerRows = new ArrayList<>();

	// Feedback & debounce for non-closing actions
	private Component feedbackMessage;
	private long feedbackUntilNanos;
	private long lastCommandRunNanos;

	public ManualScreen() {
		this(null);
	}

	public ManualScreen(Screen parent) {
		super(Component.translatable("solaria.manual.title"));
		this.parent = parent;
	}

	@Override
	protected void init() {
		ClientManualState.markAutoOpenConsumed();
		snapshot = ClientManualState.snapshot(this.minecraft);
		if (!snapshot.teacher() && activeTab == ManualTab.TEACHER) {
			activeTab = ManualTab.HOW_TO_PLAY;
			scrollOffset = 0;
			clearModalState();
		}
		layout = UiLayoutMetrics.manual(this.width, this.height, snapshot.teacher());

		commandRows.clear();
		modalPlayerRows.clear();
		modalListViewport = null;
		modalScrollbarTrack = null;

		if (modalKind != null) {
			// Still compute background content metrics so the paused background renders accurately.
			prepareBackgroundContent(false);
			buildModalWidgets();
		} else {
			buildChromeWidgets();
			prepareBackgroundContent(true);
		}
	}

	private void buildChromeWidgets() {
		addRenderableWidget(new SolariaButton(
			layout.closeButton(),
			Component.translatable("solaria.menu.close"),
			SolariaButton.Style.CLOSE_ICON,
			b -> onClose()
		));

		addRenderableWidget(new TabButton(
			layout.howToPlayTab(),
			Component.translatable("solaria.manual.tab.how_to_play"),
			ManualTab.HOW_TO_PLAY
		));
		addRenderableWidget(new TabButton(
			layout.commandsTab(),
			Component.translatable("solaria.manual.tab.commands"),
			ManualTab.COMMANDS
		));
		if (layout.showTeacherTab() && layout.teacherTab() != null) {
			addRenderableWidget(new TabButton(
				layout.teacherTab(),
				Component.translatable("solaria.manual.tab.teacher"),
				ManualTab.TEACHER
			));
		}
	}

	private void prepareBackgroundContent(boolean interactive) {
		if (activeTab == ManualTab.HOW_TO_PLAY) {
			contentHeight = measureHowToPlayHeight();
			clampMainScroll();
			return;
		}
		ManualCatalog.Tab catalogTab = activeTab == ManualTab.TEACHER
			? ManualCatalog.Tab.TEACHER
			: ManualCatalog.Tab.COMMANDS;
		buildCommandRows(ManualCatalog.entriesFor(catalogTab), interactive);
	}

	private void buildCommandRows(List<ManualCatalog.Entry> entries, boolean interactive) {
		UiLayoutMetrics.Rect vp = layout.contentViewport();
		boolean compact = layout.compact();
		int padX = compact ? 6 : 8;
		int padY = compact ? 4 : 5;
		int btnGap = compact ? 6 : 8;
		int btnW = compact
			? Math.min(108, Math.max(78, (vp.width() * 42) / 100))
			: Math.min(136, Math.max(96, (vp.width() * 34) / 100));
		int btnH = compact ? 16 : 20;
		int textMaxW = Math.max(40, vp.width() - padX * 2 - btnGap - btnW);
		int lineH = compact ? 9 : LINE_HEIGHT;
		int rowGap = layout.rowGap();

		int y = 0;
		for (ManualCatalog.Entry entry : entries) {
			ManualStateModel.ButtonState state = ManualStateModel.evaluateButton(entry, snapshot);
			List<FormattedCharSequence> descLines = this.font.split(
				Component.translatable(entry.descKey()), textMaxW
			);
			int maxDescLines = compact ? 3 : 4;
			if (descLines.size() > maxDescLines) {
				descLines = descLines.subList(0, maxDescLines);
			}
			int descH = Math.max(lineH, descLines.size() * lineH);
			int cmdH = compact ? 8 : 9;
			int textBlockH = descH + 2 + cmdH;
			int rowH = Math.max(Math.max(layout.rowHeight(), btnH + padY * 2), textBlockH + padY * 2);
			int btnOffsetY = (rowH - btnH) / 2;

			UiLayoutMetrics.Rect btnRect = new UiLayoutMetrics.Rect(
				vp.right() - padX - btnW,
				vp.y() + y + btnOffsetY - scrollOffset,
				btnW,
				btnH
			);
			SolariaButton btn = new SolariaButton(
				btnRect,
				Component.translatable(entry.labelKey()),
				SolariaButton.Style.DEFAULT,
				b -> onCommandButtonPressed(entry)
			);
			btn.active = state.enabled();
			if (!state.enabled() && state.lockTooltipKey() != null) {
				btn.setTooltip(Tooltip.create(Component.translatable(state.lockTooltipKey())));
			}
			if (interactive) {
				// Registered as a child widget for Tab focus and clicks, but rendered manually inside scissor.
				addWidget(btn);
			}
			String clippedCmd = SolariaUiKit.clipText(this.font, entry.displayCommand(), textMaxW);
			commandRows.add(new CommandRowSlot(entry, state, btn, y, rowH, btnOffsetY, descLines, clippedCmd));
			y += rowH + rowGap;
		}
		contentHeight = Math.max(0, y - rowGap);
		clampMainScroll();
		syncCommandRowPositions();
	}

	private void buildModalWidgets() {
		if (modalKind == null || modalEntry == null) {
			return;
		}
		UiLayoutMetrics.Rect body = layout.modalBodyArea();
		boolean compact = layout.compact();

		if (modalKind == ModalKind.BODY_PICKER) {
			List<AstronomyClass> bodies = ManualCatalog.bodies();
			int promptH = compact ? 10 : 12;
			int gridTop = body.y() + promptH + 2;
			int availH = Math.max(40, body.bottom() - gridTop);
			int rows = (bodies.size() + 1) / 2;
			int rowGap = compact ? 2 : 4;
			int colGap = compact ? 4 : 6;
			int btnH = Math.max(13, Math.min(compact ? 17 : 20, (availH - rowGap * (rows - 1)) / rows));
			int colW = Math.max(40, (body.width() - colGap) / 2);

			for (int i = 0; i < bodies.size(); i++) {
				AstronomyClass planet = bodies.get(i);
				int col = i % 2;
				int row = i / 2;
				UiLayoutMetrics.Rect rect = new UiLayoutMetrics.Rect(
					body.x() + col * (colW + colGap),
					gridTop + row * (btnH + rowGap),
					colW,
					btnH
				);
				addRenderableWidget(new SolariaButton(
					rect,
					Component.translatable("dimension.solariamod." + planet.id()),
					SolariaButton.Style.DEFAULT,
					b -> executeEntry(modalEntry, planet.id())
				));
			}

			int cancelW = layout.modalCancelButton().width();
			UiLayoutMetrics.Rect centeredCancel = new UiLayoutMetrics.Rect(
				layout.modalOverlay().x() + (layout.modalOverlay().width() - cancelW) / 2,
				layout.modalCancelButton().y(),
				cancelW,
				layout.modalCancelButton().height()
			);
			addRenderableWidget(new SolariaButton(
				centeredCancel,
				Component.translatable("solaria.manual.button.cancel"),
				SolariaButton.Style.DEFAULT,
				b -> closeModal()
			));
			return;
		}

		if (modalKind == ModalKind.PLAYER_PICKER) {
			int promptH = compact ? 10 : 12;
			int listTop = body.y() + promptH + 2;
			int listH = Math.max(24, body.bottom() - listTop);
			int sbW = compact ? 5 : 6;
			int sbGap = 3;
			modalListViewport = new UiLayoutMetrics.Rect(
				body.x(), listTop, Math.max(40, body.width() - sbW - sbGap), listH
			);
			modalScrollbarTrack = new UiLayoutMetrics.Rect(
				modalListViewport.right() + sbGap, listTop, sbW, listH
			);

			List<String> players = collectOnlinePlayers(modalEntry.argumentOptional());
			int rowH = compact ? 16 : 19;
			int rowGap = compact ? 2 : 3;
			int y = 0;
			String selfName = selfPlayerName();
			for (String playerArg : players) {
				Component label = playerArg.isEmpty()
					? Component.translatable("solaria.manual.picker.self")
					: (playerArg.equalsIgnoreCase(selfName)
						? Component.literal(playerArg + " (" + Component.translatable("solaria.manual.picker.self_lower").getString() + ")")
						: Component.literal(playerArg));
				UiLayoutMetrics.Rect rect = new UiLayoutMetrics.Rect(
					modalListViewport.x(),
					modalListViewport.y() + y - modalScrollOffset,
					modalListViewport.width(),
					rowH
				);
				SolariaButton btn = new SolariaButton(
					rect,
					label,
					SolariaButton.Style.DEFAULT,
					b -> onPlayerSelected(playerArg)
				);
				addWidget(btn);
				modalPlayerRows.add(new PlayerRowSlot(playerArg, btn, y, rowH));
				y += rowH + rowGap;
			}
			modalContentHeight = Math.max(0, y - rowGap);
			clampModalScroll();
			syncModalPlayerPositions();

			int cancelW = layout.modalCancelButton().width();
			UiLayoutMetrics.Rect centeredCancel = new UiLayoutMetrics.Rect(
				layout.modalOverlay().x() + (layout.modalOverlay().width() - cancelW) / 2,
				layout.modalCancelButton().y(),
				cancelW,
				layout.modalCancelButton().height()
			);
			addRenderableWidget(new SolariaButton(
				centeredCancel,
				Component.translatable("solaria.manual.button.cancel"),
				SolariaButton.Style.DEFAULT,
				b -> closeModal()
			));
			return;
		}

		// ModalKind.CONFIRM
		addRenderableWidget(new SolariaButton(
			layout.modalCancelButton(),
			Component.translatable("solaria.manual.button.cancel"),
			SolariaButton.Style.DEFAULT,
			b -> closeModal()
		));
		addRenderableWidget(new SolariaButton(
			layout.modalConfirmButton(),
			Component.translatable("solaria.manual.button.confirm"),
			SolariaButton.Style.PRIMARY,
			b -> executeEntry(modalEntry, modalSelectedArg)
		));
	}

	private void onCommandButtonPressed(ManualCatalog.Entry entry) {
		ManualStateModel.ButtonState state = ManualStateModel.evaluateButton(entry, snapshot);
		if (!state.enabled()) {
			return;
		}
		if (entry.pickerKind() == ManualCatalog.PickerKind.BODY) {
			openModal(ModalKind.BODY_PICKER, entry, null);
			return;
		}
		if (entry.pickerKind() == ManualCatalog.PickerKind.PLAYER) {
			openModal(ModalKind.PLAYER_PICKER, entry, null);
			return;
		}
		if (state.needsConfirmation()) {
			openModal(ModalKind.CONFIRM, entry, null);
			return;
		}
		executeEntry(entry, null);
	}

	private void onPlayerSelected(String argValue) {
		if (modalEntry == null) {
			return;
		}
		ManualStateModel.ButtonState state = ManualStateModel.evaluateButton(modalEntry, snapshot);
		if (state.needsConfirmation()) {
			openModal(ModalKind.CONFIRM, modalEntry, argValue);
		} else {
			executeEntry(modalEntry, argValue);
		}
	}

	private void openModal(ModalKind kind, ManualCatalog.Entry entry, String selectedArg) {
		this.modalKind = kind;
		this.modalEntry = entry;
		this.modalSelectedArg = selectedArg;
		this.modalScrollOffset = 0;
		this.draggingScrollbar = false;
		this.draggingModalScrollbar = false;
		rebuildWidgets();
	}

	private void closeModal() {
		clearModalState();
		rebuildWidgets();
	}

	private void clearModalState() {
		this.modalKind = null;
		this.modalEntry = null;
		this.modalSelectedArg = null;
		this.modalScrollOffset = 0;
		this.modalContentHeight = 0;
		this.draggingModalScrollbar = false;
	}

	private void executeEntry(ManualCatalog.Entry entry, String arg) {
		if (entry == null) {
			return;
		}
		long now = System.nanoTime();
		if (!entry.closeOnRun() && (now - lastCommandRunNanos) < COMMAND_DEBOUNCE_NANOS) {
			return;
		}
		lastCommandRunNanos = now;

		clearModalState();

		if (entry.executionKind() == ManualCatalog.ExecutionKind.CLIENT_ACTION) {
			if (ManualCatalog.SCANNER_MENU.id().equals(entry.id())) {
				closeCompletely();
				ScannerClientBridge.requestOpen();
				return;
			}
			if (ManualCatalog.TRAINING_SHOW.id().equals(entry.id())) {
				ClientTrainingState.showHud();
				showFeedback(Component.translatable("solaria.manual.feedback.training_shown"));
				rebuildWidgets();
				return;
			}
			if (ManualCatalog.TRAINING_HIDE.id().equals(entry.id())) {
				ClientTrainingState.hideHud();
				showFeedback(Component.translatable("solaria.manual.feedback.training_hidden"));
				rebuildWidgets();
				return;
			}
			return;
		}

		// SERVER_COMMAND: always execute via Minecraft's standard command pipeline.
		String command = entry.buildCommand(arg);
		if (this.minecraft == null || this.minecraft.getConnection() == null) {
			showFeedback(Component.translatable("solaria.manual.feedback.not_connected"));
			rebuildWidgets();
			return;
		}
		this.minecraft.getConnection().sendCommand(command);
		if (entry.closeOnRun()) {
			closeCompletely();
		} else {
			showFeedback(Component.translatable("solaria.manual.feedback.command_sent", "/" + command));
			rebuildWidgets();
		}
	}

	private void showFeedback(Component message) {
		this.feedbackMessage = message;
		this.feedbackUntilNanos = System.nanoTime() + FEEDBACK_DURATION_NANOS;
	}

	private void closeCompletely() {
		if (this.minecraft != null) {
			this.minecraft.setScreen(null);
		}
	}

	@Override
	public void onClose() {
		if (this.minecraft != null) {
			this.minecraft.setScreen(this.parent);
		}
	}

	@Override
	public void tick() {
		super.tick();
		if (feedbackMessage != null && System.nanoTime() > feedbackUntilNanos) {
			feedbackMessage = null;
		}
		ManualStateModel.Snapshot fresh = ClientManualState.snapshot(this.minecraft);
		if (!fresh.equals(snapshot)) {
			snapshot = fresh;
			if (!snapshot.teacher() && activeTab == ManualTab.TEACHER) {
				activeTab = ManualTab.HOW_TO_PLAY;
				scrollOffset = 0;
				clearModalState();
			} else if (modalEntry != null && !ManualStateModel.evaluateButton(modalEntry, snapshot).enabled()) {
				clearModalState();
			}
			rebuildWidgets();
		}
	}

	@Override
	public void setFocused(GuiEventListener focused) {
		super.setFocused(focused);
		if (focused == null || layout == null) {
			return;
		}
		// Keep keyboard-focused scrolled buttons completely visible (WCAG Focus Not Obscured).
		if (modalKind == null) {
			UiLayoutMetrics.Rect vp = layout.contentViewport();
			for (CommandRowSlot row : commandRows) {
				if (row.button() == focused) {
					int rowTop = row.baseY();
					int rowBottom = row.baseY() + row.height();
					if (rowTop < scrollOffset) {
						scrollOffset = rowTop;
					} else if (rowBottom > scrollOffset + vp.height()) {
						scrollOffset = rowBottom - vp.height();
					}
					clampMainScroll();
					syncCommandRowPositions();
					return;
				}
			}
		} else if (modalKind == ModalKind.PLAYER_PICKER && modalListViewport != null) {
			for (PlayerRowSlot row : modalPlayerRows) {
				if (row.button() == focused) {
					int rowTop = row.baseY();
					int rowBottom = row.baseY() + row.height();
					if (rowTop < modalScrollOffset) {
						modalScrollOffset = rowTop;
					} else if (rowBottom > modalScrollOffset + modalListViewport.height()) {
						modalScrollOffset = rowBottom - modalListViewport.height();
					}
					clampModalScroll();
					syncModalPlayerPositions();
					return;
				}
			}
		}
	}

	@Override
	public boolean keyPressed(KeyEvent event) {
		if (event.key() == GLFW.GLFW_KEY_ESCAPE) {
			if (modalKind != null) {
				closeModal();
				return true;
			}
			onClose();
			return true;
		}
		if (SolariaClient.isManualKey(event)) {
			onClose();
			return true;
		}
		return super.keyPressed(event);
	}

	@Override
	public boolean mouseScrolled(double mouseX, double mouseY, double scrollX, double scrollY) {
		if (modalKind == ModalKind.PLAYER_PICKER && modalListViewport != null) {
			int maxScroll = maxModalScroll();
			if (maxScroll > 0) {
				modalScrollOffset = clamp(modalScrollOffset - (int) Math.round(scrollY * 18.0), 0, maxScroll);
				syncModalPlayerPositions();
				return true;
			}
			return false;
		}
		if (modalKind == null && layout != null) {
			int maxScroll = maxMainScroll();
			if (maxScroll > 0) {
				scrollOffset = clamp(scrollOffset - (int) Math.round(scrollY * 20.0), 0, maxScroll);
				syncCommandRowPositions();
				return true;
			}
		}
		return super.mouseScrolled(mouseX, mouseY, scrollX, scrollY);
	}

	@Override
	public boolean mouseClicked(MouseButtonEvent event, boolean doubleClick) {
		double mx = event.x();
		double my = event.y();

		if (modalKind == ModalKind.PLAYER_PICKER) {
			if (event.button() == 0 && modalScrollbarTrack != null && isInsideHitTrack(modalScrollbarTrack, mx, my)) {
				startModalScrollbarDrag(my);
				return true;
			}
			if (modalListViewport != null && !isInside(modalListViewport, mx, my)) {
				// Prevent scrolled-out player buttons from eating clicks meant for Cancel or outside the list.
				for (PlayerRowSlot row : modalPlayerRows) {
					row.button().visible = false;
				}
				try {
					return super.mouseClicked(event, doubleClick);
				} finally {
					for (PlayerRowSlot row : modalPlayerRows) {
						row.button().visible = true;
					}
				}
			}
			return super.mouseClicked(event, doubleClick);
		}

		if (modalKind != null) {
			return super.mouseClicked(event, doubleClick);
		}

		if (event.button() == 0 && layout != null && isInsideHitTrack(layout.scrollbarTrack(), mx, my)) {
			startMainScrollbarDrag(my);
			return true;
		}

		if (layout != null && !isInside(layout.contentViewport(), mx, my)) {
			// Prevent scrolled-out command row buttons from intercepting clicks on tabs or Close.
			for (CommandRowSlot row : commandRows) {
				row.button().visible = false;
			}
			try {
				return super.mouseClicked(event, doubleClick);
			} finally {
				for (CommandRowSlot row : commandRows) {
					row.button().visible = true;
				}
			}
		}

		return super.mouseClicked(event, doubleClick);
	}

	@Override
	public boolean mouseDragged(MouseButtonEvent event, double dragX, double dragY) {
		if (draggingModalScrollbar && modalScrollbarTrack != null && modalListViewport != null) {
			updateModalScrollFromPointer(event.y());
			return true;
		}
		if (draggingScrollbar && layout != null) {
			updateMainScrollFromPointer(event.y());
			return true;
		}
		return super.mouseDragged(event, dragX, dragY);
	}

	@Override
	public boolean mouseReleased(MouseButtonEvent event) {
		draggingScrollbar = false;
		draggingModalScrollbar = false;
		return super.mouseReleased(event);
	}

	@Override
	public void extractRenderState(GuiGraphicsExtractor g, int mouseX, int mouseY, float partialTick) {
		if (snapshot == null) {
			snapshot = ClientManualState.snapshot(this.minecraft);
		}
		if (layout == null) {
			layout = UiLayoutMetrics.manual(this.width, this.height, snapshot.teacher());
		}

		boolean lowEffects = snapshot.lowEffects();
		SolariaUiKit.drawBackdrop(g, this.width, this.height, System.currentTimeMillis() / 1000f, lowEffects);

		float progress = openProgress(lowEffects);
		int entranceOffsetY = Math.round((1f - progress) * 6f);
		boolean animate = entranceOffsetY != 0;
		if (animate) {
			g.pose().pushMatrix();
			g.pose().translate(0f, (float) entranceOffsetY);
		}

		int headerH = layout.header().height();
		String title = Component.translatable("solaria.manual.title").getString();
		String chipText = snapshot.starChartCount() + " / " + StarChart.TOTAL;
		int chipDot = snapshot.allBodiesExplored() ? SolariaUiKit.DOT_GREEN : SolariaUiKit.DOT_CYAN;
		SolariaUiKit.drawPanel(g, this.font, layout.panel(), title, headerH, layout.headerChip(), chipText, chipDot);

		// When a modal is open, draw passive tab visuals behind the scrim.
		if (modalKind != null) {
			drawPassiveTabs(g);
		}

		UiLayoutMetrics.Rect vp = layout.contentViewport();
		boolean mouseInVp = modalKind == null && isInside(vp, mouseX, mouseY);
		int clippedMouseX = mouseInVp ? mouseX : -10_000;
		int clippedMouseY = mouseInVp ? mouseY : -10_000;

		g.enableScissor(vp.x(), vp.y(), vp.right(), vp.bottom());
		if (activeTab == ManualTab.HOW_TO_PLAY) {
			renderHowToPlay(g);
		} else {
			renderCommandRows(g, clippedMouseX, clippedMouseY, partialTick);
		}
		g.disableScissor();

		boolean sbHighlighted = modalKind == null
			&& (draggingScrollbar || isInsideHitTrack(layout.scrollbarTrack(), mouseX, mouseY));
		SolariaUiKit.drawScrollbar(g, layout.scrollbarTrack(), vp.height(), contentHeight, scrollOffset, sbHighlighted);

		renderFooterOrCompactFeedback(g);

		if (modalKind != null) {
			renderModalOverlay(g, mouseX, mouseY, partialTick);
		}

		super.extractRenderState(g, mouseX, mouseY, partialTick);

		if (animate) {
			g.pose().popMatrix();
		}
	}

	private float openProgress(boolean lowEffects) {
		if (lowEffects) {
			return 1.0f;
		}
		float elapsed = (System.nanoTime() - openedAtNanos) / (float) OPEN_ANIM_NANOS;
		return SolariaUiKit.easeOutCubic(elapsed);
	}

	private void drawPassiveTabs(GuiGraphicsExtractor g) {
		SolariaUiKit.drawTabButton(
			g, this.font, layout.howToPlayTab(),
			Component.translatable("solaria.manual.tab.how_to_play").getString(),
			activeTab == ManualTab.HOW_TO_PLAY, false, false
		);
		SolariaUiKit.drawTabButton(
			g, this.font, layout.commandsTab(),
			Component.translatable("solaria.manual.tab.commands").getString(),
			activeTab == ManualTab.COMMANDS, false, false
		);
		if (layout.showTeacherTab() && layout.teacherTab() != null) {
			SolariaUiKit.drawTabButton(
				g, this.font, layout.teacherTab(),
				Component.translatable("solaria.manual.tab.teacher").getString(),
				activeTab == ManualTab.TEACHER, false, false
			);
		}
	}

	private int measureHowToPlayHeight() {
		return renderOrMeasureHowToPlay(null);
	}

	private void renderHowToPlay(GuiGraphicsExtractor g) {
		contentHeight = renderOrMeasureHowToPlay(g);
		clampMainScroll();
	}

	private int renderOrMeasureHowToPlay(GuiGraphicsExtractor g) {
		UiLayoutMetrics.Rect vp = layout.contentViewport();
		boolean compact = layout.compact();
		int padX = compact ? 6 : 8;
		int padY = compact ? 4 : 6;
		int lineH = compact ? 9 : LINE_HEIGHT;
		int sectionGap = compact ? 6 : 9;
		int itemGap = compact ? 3 : 4;
		int x = vp.x();
		int w = vp.width();
		int y = 0;

		ManualStateModel.GuideState guide = ManualStateModel.evaluateGuide(snapshot);

		// 1. Prominent top "Next step" callout banner
		Object[] nextArgs = guide.nextStepArgs().toArray(Object[]::new);
		Component nextText = Component.translatable(guide.nextStepLangKey(), nextArgs);
		int bannerTextW = Math.max(40, w - padX * 2 - 4);
		List<FormattedCharSequence> nextLines = this.font.split(nextText, bannerTextW);
		int bannerH = padY + 10 + nextLines.size() * lineH + padY;
		if (g != null) {
			int drawY = vp.y() + y - scrollOffset;
			if (drawY + bannerH >= vp.y() && drawY <= vp.bottom()) {
				UiLayoutMetrics.Rect bannerRect = new UiLayoutMetrics.Rect(x, drawY, w, bannerH);
				SolariaUiKit.drawAccentWell(g, bannerRect, SolariaUiKit.WELL_LIGHT, SolariaUiKit.CYAN_ACCENT);
				String heading = Component.translatable("solaria.manual.next_step.heading").getString();
				g.text(this.font, heading, x + padX + 2, drawY + padY, SolariaUiKit.DOT_CYAN, false);
				int ly = drawY + padY + 10;
				for (FormattedCharSequence line : nextLines) {
					g.text(this.font, line, x + padX + 2, ly, SolariaUiKit.TEXT_DARK, false);
					ly += lineH;
				}
			}
		}
		y += bannerH + sectionGap;

		// 2. Scrollable progression steps
		if (g != null) {
			int drawY = vp.y() + y - scrollOffset;
			if (drawY + 14 >= vp.y() && drawY <= vp.bottom()) {
				SolariaUiKit.drawSectionHeader(
					g, this.font, x, drawY, w,
					Component.translatable("solaria.manual.section.steps").getString()
				);
			}
		}
		y += 14;

		List<ManualStateModel.StepState> steps = guide.visibleSteps();
		int badgeSize = compact ? 13 : 15;
		int stepTextXOffset = padX + badgeSize + 6;
		int stepTextW = Math.max(40, w - stepTextXOffset - padX);
		String nowTag = Component.translatable("solaria.manual.step.current").getString();
		int nowTagW = this.font.width(nowTag) + 6;

		for (int i = 0; i < steps.size(); i++) {
			ManualStateModel.StepState stepState = steps.get(i);
			ManualStateModel.StepStatus status = stepState.status();
			boolean isCurrent = status == ManualStateModel.StepStatus.CURRENT;
			boolean isDone = status == ManualStateModel.StepStatus.DONE;

			String titleText = Component.translatable(stepState.step().titleKey()).getString();
			List<FormattedCharSequence> descLines = this.font.split(
				Component.translatable(stepState.step().descKey()), stepTextW
			);
			int cardH = Math.max(badgeSize + padY * 2, padY + lineH + 1 + descLines.size() * lineH + padY);

			if (g != null) {
				int drawY = vp.y() + y - scrollOffset;
				if (drawY + cardH >= vp.y() && drawY <= vp.bottom()) {
					UiLayoutMetrics.Rect cardRect = new UiLayoutMetrics.Rect(x, drawY, w, cardH);
					if (isCurrent) {
						SolariaUiKit.drawAccentWell(g, cardRect, SolariaUiKit.WELL_LIGHT, SolariaUiKit.CYAN_ACCENT);
					} else {
						SolariaUiKit.drawWell(g, cardRect, isDone ? SolariaUiKit.CHIP_BG : SolariaUiKit.WELL_LIGHT);
					}

					int badgeColor = isDone ? SolariaUiKit.DOT_GREEN
						: (isCurrent ? SolariaUiKit.DOT_CYAN : SolariaUiKit.DOT_IDLE);
					String badgeLabel = isDone ? "\u2713" : String.valueOf(i + 1);
					SolariaUiKit.drawStepBadge(
						g, this.font, x + padX, drawY + (cardH - badgeSize) / 2,
						badgeSize, badgeLabel, badgeColor, isDone || isCurrent
					);

					int titleMaxW = isCurrent ? Math.max(24, stepTextW - nowTagW - 4) : stepTextW;
					String clippedTitle = SolariaUiKit.clipText(this.font, titleText, titleMaxW);
					int titleInk = (isCurrent || isDone) ? SolariaUiKit.TEXT_DARK : SolariaUiKit.TEXT_MUTED;
					g.text(this.font, clippedTitle, x + stepTextXOffset, drawY + padY, titleInk, false);

					if (isCurrent) {
						int tagX = x + w - padX - nowTagW;
						int tagY = drawY + padY - 1;
						g.fill(tagX, tagY, tagX + nowTagW, tagY + 10, SolariaUiKit.DOT_CYAN);
						g.text(this.font, nowTag, tagX + 3, tagY + 1, SolariaUiKit.TEXT_WHITE, false);
					}

					int descInk = isCurrent ? SolariaUiKit.TEXT_DARK : SolariaUiKit.TEXT_MUTED;
					int ly = drawY + padY + lineH + 1;
					for (FormattedCharSequence line : descLines) {
						g.text(this.font, line, x + stepTextXOffset, ly, descInk, false);
						ly += lineH;
					}
				}
			}
			y += cardH + itemGap;
		}
		y += sectionGap - itemGap;

		// 3. Quick tips / world guide section (all 4 required classroom details)
		if (g != null) {
			int drawY = vp.y() + y - scrollOffset;
			if (drawY + 14 >= vp.y() && drawY <= vp.bottom()) {
				SolariaUiKit.drawSectionHeader(
					g, this.font, x, drawY, w,
					Component.translatable("solaria.manual.section.tips").getString()
				);
			}
		}
		y += 14;

		Optional<String> wikiKey = OracleIndexBridge.wikiKeyDisplayName(this.minecraft);
		Component wikiTip = wikiKey
			.map(k -> Component.translatable("solaria.manual.tip.wiki_installed", k))
			.orElseGet(() -> Component.translatable("solaria.manual.tip.wiki_missing"));

		List<Component> tips = List.of(
			Component.translatable("solaria.manual.tip.stage3"),
			Component.translatable("solaria.manual.tip.planets"),
			Component.translatable("solaria.manual.tip.star_chart", snapshot.starChartCount(), StarChart.TOTAL),
			wikiTip
		);
		int[] tipDots = new int[] {
			SolariaUiKit.DOT_AMBER,
			SolariaUiKit.DOT_CYAN,
			snapshot.allBodiesExplored() ? SolariaUiKit.DOT_GREEN : SolariaUiKit.DOT_CYAN,
			wikiKey.isPresent() ? SolariaUiKit.DOT_GREEN : SolariaUiKit.DOT_IDLE
		};

		int tipTextW = Math.max(40, w - padX * 2 - 10);
		for (int i = 0; i < tips.size(); i++) {
			List<FormattedCharSequence> lines = this.font.split(tips.get(i), tipTextW);
			int cardH = padY * 2 + Math.max(lineH, lines.size() * lineH);
			if (g != null) {
				int drawY = vp.y() + y - scrollOffset;
				if (drawY + cardH >= vp.y() && drawY <= vp.bottom()) {
					UiLayoutMetrics.Rect tipRect = new UiLayoutMetrics.Rect(x, drawY, w, cardH);
					SolariaUiKit.drawWell(g, tipRect, SolariaUiKit.WELL_LIGHT);
					int dotY = drawY + padY + 2;
					g.fill(x + padX, dotY, x + padX + 4, dotY + 4, tipDots[i]);
					int ly = drawY + padY;
					for (FormattedCharSequence line : lines) {
						g.text(this.font, line, x + padX + 8, ly, SolariaUiKit.TEXT_DARK, false);
						ly += lineH;
					}
				}
			}
			y += cardH + itemGap;
		}

		return Math.max(0, y - itemGap);
	}

	private void renderCommandRows(GuiGraphicsExtractor g, int mouseX, int mouseY, float partialTick) {
		UiLayoutMetrics.Rect vp = layout.contentViewport();
		boolean compact = layout.compact();
		int padX = compact ? 6 : 8;
		int padY = compact ? 4 : 5;
		int lineH = compact ? 9 : LINE_HEIGHT;

		for (CommandRowSlot row : commandRows) {
			int drawY = vp.y() + row.baseY() - scrollOffset;
			int drawBottom = drawY + row.height();
			if (drawBottom < vp.y() || drawY > vp.bottom()) {
				continue;
			}
			UiLayoutMetrics.Rect card = new UiLayoutMetrics.Rect(vp.x(), drawY, vp.width(), row.height());
			boolean enabled = row.state().enabled();
			boolean rowHighlighted = enabled && (row.button().isMouseOver(mouseX, mouseY) || row.button().isFocused());
			if (rowHighlighted) {
				SolariaUiKit.drawAccentWell(g, card, SolariaUiKit.WELL_LIGHT, SolariaUiKit.CYAN_ACCENT);
			} else if (enabled) {
				SolariaUiKit.drawWell(g, card, SolariaUiKit.WELL_LIGHT);
			} else {
				SolariaUiKit.drawAccentWell(g, card, SolariaUiKit.CHIP_BG, SolariaUiKit.DOT_IDLE);
			}

			int tx = vp.x() + padX;
			int ty = drawY + padY;
			int descColor = enabled ? SolariaUiKit.TEXT_DARK : SolariaUiKit.TEXT_MUTED;
			for (FormattedCharSequence line : row.descLines()) {
				g.text(this.font, line, tx, ty, descColor, false);
				ty += lineH;
			}
			g.text(this.font, row.clippedCommand(), tx, ty + 1, SolariaUiKit.TEXT_MUTED, false);

			row.button().extractRenderState(g, mouseX, mouseY, partialTick);
		}
	}

	private void renderFooterOrCompactFeedback(GuiGraphicsExtractor g) {
		boolean hasFeedback = feedbackMessage != null && System.nanoTime() <= feedbackUntilNanos;
		UiLayoutMetrics.Rect footer = layout.footer();
		if (footer != null) {
			SolariaUiKit.drawWell(g, footer, SolariaUiKit.CHIP_BG);
			int dotColor = hasFeedback ? SolariaUiKit.DOT_GREEN : SolariaUiKit.DOT_CYAN;
			int dotY = footer.y() + (footer.height() - 4) / 2;
			g.fill(footer.x() + 5, dotY, footer.x() + 9, dotY + 4, dotColor);

			Component text = hasFeedback
				? feedbackMessage
				: Component.translatable("solaria.manual.footer.hint", Component.keybind(SolariaClient.MANUAL_KEY_NAME));
			String clipped = SolariaUiKit.clipText(this.font, text.getString(), footer.width() - 18);
			int ty = footer.y() + (footer.height() - 8) / 2;
			g.text(this.font, clipped, footer.x() + 13, ty, SolariaUiKit.TEXT_DARK, false);
			return;
		}
		if (hasFeedback && modalKind == null) {
			// Compact screen (< 220px tall) has no permanent footer; float transient feedback neatly at bottom.
			UiLayoutMetrics.Rect vp = layout.contentViewport();
			int pillH = 13;
			UiLayoutMetrics.Rect pill = new UiLayoutMetrics.Rect(vp.x(), vp.bottom() - pillH, vp.width(), pillH);
			SolariaUiKit.drawAccentWell(g, pill, SolariaUiKit.PANEL_BG, SolariaUiKit.DOT_GREEN);
			String clipped = SolariaUiKit.clipText(this.font, feedbackMessage.getString(), pill.width() - 12);
			g.text(this.font, clipped, pill.x() + 6, pill.y() + 2, SolariaUiKit.TEXT_DARK, false);
		}
	}

	private void renderModalOverlay(GuiGraphicsExtractor g, int mouseX, int mouseY, float partialTick) {
		SolariaUiKit.drawModalScrim(g, layout.panel());
		UiLayoutMetrics.Rect modal = layout.modalOverlay();
		String modalTitle = modalKind == ModalKind.CONFIRM
			? Component.translatable("solaria.manual.confirm.title").getString()
			: Component.translatable(modalEntry.labelKey()).getString();
		SolariaUiKit.drawModalPanel(g, this.font, modal, modalTitle, layout.modalHeaderHeight());

		UiLayoutMetrics.Rect body = layout.modalBodyArea();
		if (modalKind == ModalKind.BODY_PICKER) {
			String hint = SolariaUiKit.clipText(
				this.font,
				Component.translatable("solaria.manual.picker.body_hint").getString(),
				body.width()
			);
			g.text(this.font, hint, body.x(), body.y(), SolariaUiKit.TEXT_MUTED, false);
			return;
		}

		if (modalKind == ModalKind.PLAYER_PICKER) {
			String hint = SolariaUiKit.clipText(
				this.font,
				Component.translatable("solaria.manual.picker.player_hint").getString(),
				body.width()
			);
			g.text(this.font, hint, body.x(), body.y(), SolariaUiKit.TEXT_MUTED, false);

			if (modalListViewport != null) {
				if (modalPlayerRows.isEmpty()) {
					SolariaUiKit.drawWell(g, modalListViewport, SolariaUiKit.WELL_LIGHT);
					SolariaUiKit.drawCenteredLines(
						g, this.font, Component.translatable("solaria.manual.picker.no_players"),
						modalListViewport.x() + modalListViewport.width() / 2,
						modalListViewport.y() + Math.max(4, (modalListViewport.height() - 8) / 2),
						modalListViewport.width() - 10, LINE_HEIGHT, modalListViewport.bottom() - 2,
						SolariaUiKit.TEXT_MUTED, false
					);
				} else {
					boolean inModalVp = isInside(modalListViewport, mouseX, mouseY);
					int cmx = inModalVp ? mouseX : -10_000;
					int cmy = inModalVp ? mouseY : -10_000;
					g.enableScissor(
						modalListViewport.x(), modalListViewport.y(),
						modalListViewport.right(), modalListViewport.bottom()
					);
					for (PlayerRowSlot row : modalPlayerRows) {
						int drawY = modalListViewport.y() + row.baseY() - modalScrollOffset;
						if (drawY + row.height() < modalListViewport.y() || drawY > modalListViewport.bottom()) {
							continue;
						}
						row.button().extractRenderState(g, cmx, cmy, partialTick);
					}
					g.disableScissor();
				}
				if (modalScrollbarTrack != null) {
					boolean hl = draggingModalScrollbar || isInsideHitTrack(modalScrollbarTrack, mouseX, mouseY);
					SolariaUiKit.drawScrollbar(
						g, modalScrollbarTrack, modalListViewport.height(), modalContentHeight, modalScrollOffset, hl
					);
				}
			}
			return;
		}

		// ModalKind.CONFIRM
		SolariaUiKit.drawAccentWell(g, body, SolariaUiKit.WELL_LIGHT, SolariaUiKit.DOT_AMBER);
		Component prompt = buildConfirmPrompt(modalEntry, modalSelectedArg);
		int textW = Math.max(30, body.width() - 16);
		int lineH = layout.compact() ? 9 : LINE_HEIGHT;
		int y = body.y() + (layout.compact() ? 5 : 8);
		int maxPromptBottom = body.bottom() - 14;
		for (FormattedCharSequence line : this.font.split(prompt, textW)) {
			if (y + 8 > maxPromptBottom) {
				break;
			}
			g.text(this.font, line, body.x() + 9, y, SolariaUiKit.TEXT_DARK, false);
			y += lineH;
		}
		if (body.height() >= 34) {
			String preview = "/" + modalEntry.buildCommand(modalSelectedArg);
			String clippedPreview = SolariaUiKit.clipText(this.font, preview, textW);
			g.text(this.font, clippedPreview, body.x() + 9, body.bottom() - 11, SolariaUiKit.TEXT_MUTED, false);
		}
	}

	private Component buildConfirmPrompt(ManualCatalog.Entry entry, String arg) {
		String key = entry.confirmKey();
		if (key == null) {
			return Component.translatable(entry.descKey());
		}
		if (entry.pickerKind() == ManualCatalog.PickerKind.PLAYER) {
			String target = (arg == null || arg.isBlank())
				? Component.translatable("solaria.manual.picker.self_lower").getString()
				: arg;
			return Component.translatable(key, target);
		}
		return Component.translatable(key);
	}

	private List<String> collectOnlinePlayers(boolean includeSelfFallback) {
		Set<String> names = new TreeSet<>(String.CASE_INSENSITIVE_ORDER);
		if (this.minecraft != null && this.minecraft.getConnection() != null) {
			for (PlayerInfo info : this.minecraft.getConnection().getOnlinePlayers()) {
				if (info != null && info.getProfile() != null) {
					String name = info.getProfile().name();
					if (name != null && !name.isBlank()) {
						names.add(name);
					}
				}
			}
		}
		List<String> result = new ArrayList<>();
		if (includeSelfFallback) {
			// Empty arg runs optional-self commands like `/solaria intro unlock` on the sender.
			result.add("");
			String self = selfPlayerName();
			if (self != null && !self.isBlank()) {
				names.remove(self);
			}
		}
		result.addAll(names);
		return result;
	}

	private String selfPlayerName() {
		if (this.minecraft == null || this.minecraft.player == null) {
			return null;
		}
		return this.minecraft.player.getGameProfile().name();
	}

	private int maxMainScroll() {
		return layout == null ? 0 : Math.max(0, contentHeight - layout.contentViewport().height());
	}

	private void clampMainScroll() {
		scrollOffset = clamp(scrollOffset, 0, maxMainScroll());
	}

	private void syncCommandRowPositions() {
		if (layout == null) {
			return;
		}
		UiLayoutMetrics.Rect vp = layout.contentViewport();
		for (CommandRowSlot row : commandRows) {
			row.button().setY(vp.y() + row.baseY() + row.buttonOffsetY() - scrollOffset);
		}
	}

	private int maxModalScroll() {
		return modalListViewport == null ? 0 : Math.max(0, modalContentHeight - modalListViewport.height());
	}

	private void clampModalScroll() {
		modalScrollOffset = clamp(modalScrollOffset, 0, maxModalScroll());
	}

	private void syncModalPlayerPositions() {
		if (modalListViewport == null) {
			return;
		}
		for (PlayerRowSlot row : modalPlayerRows) {
			row.button().setY(modalListViewport.y() + row.baseY() - modalScrollOffset);
		}
	}

	private void startMainScrollbarDrag(double pointerY) {
		UiLayoutMetrics.Rect track = layout.scrollbarTrack();
		UiLayoutMetrics.Rect thumb = UiLayoutMetrics.ManualLayout.scrollbarThumb(
			track, layout.contentViewport().height(), contentHeight, scrollOffset
		);
		if (thumb == null) {
			return;
		}
		draggingScrollbar = true;
		if (pointerY >= thumb.y() && pointerY <= thumb.bottom()) {
			scrollbarGrabOffset = (int) Math.round(pointerY - thumb.y());
		} else {
			scrollbarGrabOffset = thumb.height() / 2;
			updateMainScrollFromPointer(pointerY);
		}
	}

	private void updateMainScrollFromPointer(double pointerY) {
		UiLayoutMetrics.Rect track = layout.scrollbarTrack();
		UiLayoutMetrics.Rect thumb = UiLayoutMetrics.ManualLayout.scrollbarThumb(
			track, layout.contentViewport().height(), contentHeight, scrollOffset
		);
		if (thumb == null) {
			return;
		}
		int travel = Math.max(1, track.height() - thumb.height());
		double rel = clamp((int) Math.round(pointerY - track.y() - scrollbarGrabOffset), 0, travel);
		scrollOffset = clamp((int) Math.round((rel / travel) * maxMainScroll()), 0, maxMainScroll());
		syncCommandRowPositions();
	}

	private void startModalScrollbarDrag(double pointerY) {
		UiLayoutMetrics.Rect thumb = UiLayoutMetrics.ManualLayout.scrollbarThumb(
			modalScrollbarTrack, modalListViewport.height(), modalContentHeight, modalScrollOffset
		);
		if (thumb == null) {
			return;
		}
		draggingModalScrollbar = true;
		if (pointerY >= thumb.y() && pointerY <= thumb.bottom()) {
			modalScrollbarGrabOffset = (int) Math.round(pointerY - thumb.y());
		} else {
			modalScrollbarGrabOffset = thumb.height() / 2;
			updateModalScrollFromPointer(pointerY);
		}
	}

	private void updateModalScrollFromPointer(double pointerY) {
		UiLayoutMetrics.Rect thumb = UiLayoutMetrics.ManualLayout.scrollbarThumb(
			modalScrollbarTrack, modalListViewport.height(), modalContentHeight, modalScrollOffset
		);
		if (thumb == null) {
			return;
		}
		int travel = Math.max(1, modalScrollbarTrack.height() - thumb.height());
		double rel = clamp((int) Math.round(pointerY - modalScrollbarTrack.y() - modalScrollbarGrabOffset), 0, travel);
		modalScrollOffset = clamp((int) Math.round((rel / travel) * maxModalScroll()), 0, maxModalScroll());
		syncModalPlayerPositions();
	}

	private static boolean isInside(UiLayoutMetrics.Rect r, double x, double y) {
		return r != null && x >= r.x() && x < r.right() && y >= r.y() && y < r.bottom();
	}

	private static boolean isInsideHitTrack(UiLayoutMetrics.Rect track, double x, double y) {
		return track != null && x >= track.x() - 2 && x <= track.right() + 2
			&& y >= track.y() && y <= track.bottom();
	}

	private static int clamp(int value, int min, int max) {
		return Math.max(min, Math.min(max, value));
	}

	@Override
	public boolean isPauseScreen() {
		return false;
	}

	/** Focusable ceramic-slate tab button backed by {@link SolariaUiKit#drawTabButton}. */
	private final class TabButton extends Button {
		private final UiLayoutMetrics.Rect rect;
		private final ManualTab tab;

		TabButton(UiLayoutMetrics.Rect rect, Component label, ManualTab tab) {
			super(rect.x(), rect.y(), rect.width(), rect.height(), label, b -> switchTab(tab), DEFAULT_NARRATION);
			this.rect = rect;
			this.tab = tab;
		}

		@Override
		protected void extractContents(GuiGraphicsExtractor g, int mouseX, int mouseY, float partialTick) {
			SolariaUiKit.drawTabButton(
				g,
				Minecraft.getInstance().font,
				rect,
				this.getMessage().getString(),
				activeTab == tab,
				this.isHovered(),
				this.isFocused()
			);
		}
	}

	private void switchTab(ManualTab next) {
		if (next == activeTab) {
			return;
		}
		if (next == ManualTab.TEACHER && (snapshot == null || !snapshot.teacher())) {
			return;
		}
		activeTab = next;
		scrollOffset = 0;
		draggingScrollbar = false;
		rebuildWidgets();
	}
}
