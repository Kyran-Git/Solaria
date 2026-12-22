package net.kyrangit.solaria.item;

import java.util.function.Consumer;
import net.minecraft.network.chat.Component;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.TooltipFlag;
import net.minecraft.world.item.component.TooltipDisplay;
import net.minecraft.world.level.Level;

/**
 * Solaria Manual item. Right-click opens the in-game Solaria Manual on the client,
 * showing guided mission steps, quick tips, student actions, and (for teachers)
 * classroom controls.
 *
 * <p>The actual screen class lives in the client source set; the common side only
 * dispatches a request-to-open signal via a small client-only bridge, loaded
 * reflectively so common code never imports client-only types.
 */
public final class ManualItem extends Item {
	public static final String TOOLTIP_LINE_1_KEY = "item.solariamod.manual.tooltip.line1";
	public static final String TOOLTIP_LINE_2_KEY = "item.solariamod.manual.tooltip.line2";

	public ManualItem(Properties properties) {
		super(properties);
	}

	@Override
	public InteractionResult use(Level level, Player player, InteractionHand hand) {
		if (level.isClientSide()) {
			requestOpenManualScreen();
			return InteractionResult.SUCCESS;
		}
		return InteractionResult.CONSUME;
	}

	@Override
	public void appendHoverText(
		ItemStack stack,
		TooltipContext context,
		TooltipDisplay display,
		Consumer<Component> tooltip,
		TooltipFlag flag
	) {
		tooltip.accept(Component.translatable(TOOLTIP_LINE_1_KEY));
		tooltip.accept(Component.translatable(TOOLTIP_LINE_2_KEY));
	}

	/**
	 * Dispatches to the client-side screen opener without a hard dependency on
	 * client-only classes. Any failure (dedicated server, missing client source set)
	 * is ignored so right-clicking the item can never crash the game.
	 */
	private static void requestOpenManualScreen() {
		try {
			Class<?> bridge = Class.forName("net.kyrangit.solaria.client.ManualClientBridge");
			bridge.getMethod("requestOpen").invoke(null);
		} catch (ReflectiveOperationException | LinkageError ignored) {
			// No client bridge available (dedicated server or client source set not loaded).
		}
	}
}
