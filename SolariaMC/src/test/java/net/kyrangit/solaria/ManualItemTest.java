package net.kyrangit.solaria;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.awt.image.BufferedImage;
import java.io.IOException;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.UUID;
import javax.imageio.ImageIO;
import net.kyrangit.solaria.intro.IntroHub;
import net.kyrangit.solaria.item.ManualItem;
import net.kyrangit.solaria.item.SolariaItems;
import net.kyrangit.solaria.manual.ManualSync;
import net.kyrangit.solaria.manual.ManualSync.FirstJoinItemAction;
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.Item;
import net.minecraft.world.level.Level;

/**
 * Verifies the Solaria Manual item registration contract, max stack size 1,
 * MC 26.1.2 item/model/texture/lang assets, client bridge reflective contract,
 * and idempotent first-join grant decision logic.
 */
public final class ManualItemTest {
	private static final Path ASSETS_ROOT = Path.of("src", "main", "resources", "assets", "solariamod");
	private static final Path ITEM_DEF_PATH = ASSETS_ROOT.resolve(Path.of("items", "manual.json"));
	private static final Path MODEL_PATH = ASSETS_ROOT.resolve(Path.of("models", "item", "manual.json"));
	private static final Path TEXTURE_PATH = ASSETS_ROOT.resolve(Path.of("textures", "item", "manual.png"));
	private static final Path EN_US_LANG_PATH = ASSETS_ROOT.resolve(Path.of("lang", "en_us.json"));

	private static int assertions;

	public static void main(String[] args) throws Exception {
		SharedConstants.tryDetectVersion();
		Bootstrap.bootStrap();
		verifyItemSpecAndRegistrationContract();
		verifyClientBridgeContract();
		verifyAssetsAndLang();
		verifyFirstJoinGrantDecision();
		verifyDeferredJoinQueue();

		System.out.println("Manual item check (synthetic): " + assertions + " assertions passed.");
	}

	private static void verifyItemSpecAndRegistrationContract() throws Exception {
		// Verify the specification used to register SolariaItems.MANUAL.
		check(SolariaItems.Spec.MANUAL_KEY != null, "Spec.MANUAL_KEY must not be null");
		check(SolariaItems.Spec.MANUAL_KEY.isFor(Registries.ITEM), "Spec.MANUAL_KEY must target minecraft:item registry");
		check(SolariaItems.Spec.MANUAL_KEY.identifier().equals(SolariaMod.id("manual")),
			"Spec.MANUAL_KEY identifier must be solariamod:manual");
		check(SolariaItems.Spec.MANUAL_MAX_STACK_SIZE == 1,
			"Spec.MANUAL_MAX_STACK_SIZE must be 1");
		Item.Properties props = SolariaItems.Spec.manualProperties();
		check(props != null, "Spec.manualProperties() must return non-null Item.Properties");

		// Verify SolariaItems declares public static final MANUAL_KEY, MANUAL, and register()
		// without triggering <clinit> against the frozen headless vanilla registry.
		Class<?> itemsClass = Class.forName(
			"net.kyrangit.solaria.item.SolariaItems",
			false,
			ManualItemTest.class.getClassLoader()
		);
		Field manualKeyField = itemsClass.getDeclaredField("MANUAL_KEY");
		checkPublicStaticFinal(manualKeyField, ResourceKey.class, "SolariaItems.MANUAL_KEY");
		Field manualField = itemsClass.getDeclaredField("MANUAL");
		checkPublicStaticFinal(manualField, Item.class, "SolariaItems.MANUAL");
		Method registerMethod = itemsClass.getDeclaredMethod("register");
		check(Modifier.isPublic(registerMethod.getModifiers()) && Modifier.isStatic(registerMethod.getModifiers()),
			"SolariaItems.register() must be public static");

		// Verify ManualItem subclasses Item and overrides use(...) cleanly.
		check(Item.class.isAssignableFrom(ManualItem.class), "ManualItem must extend net.minecraft.world.item.Item");
		Method useMethod = ManualItem.class.getDeclaredMethod("use", Level.class, Player.class, InteractionHand.class);
		check(useMethod.getReturnType() == InteractionResult.class, "ManualItem.use must return InteractionResult");
	}

	private static void verifyClientBridgeContract() throws Exception {
		Class<?> bridge = Class.forName("net.kyrangit.solaria.client.ManualClientBridge");
		Method requestOpen = bridge.getMethod("requestOpen");
		int mods = requestOpen.getModifiers();
		check(Modifier.isPublic(mods) && Modifier.isStatic(mods),
			"ManualClientBridge.requestOpen() must be public static");
		check(requestOpen.getReturnType() == void.class,
			"ManualClientBridge.requestOpen() must return void");

		Method clearPending = bridge.getMethod("clearPending");
		check(Modifier.isPublic(clearPending.getModifiers()) && Modifier.isStatic(clearPending.getModifiers()),
			"ManualClientBridge.clearPending() must be public static");
		Method install = bridge.getMethod("install");
		check(Modifier.isPublic(install.getModifiers()) && Modifier.isStatic(install.getModifiers()),
			"ManualClientBridge.install() must be public static");
	}

	private static void verifyAssetsAndLang() throws IOException {
		// 1. MC 26.1.2 item definition JSON
		check(Files.isRegularFile(ITEM_DEF_PATH), "item definition exists at " + ITEM_DEF_PATH);
		JsonObject itemDef = parseObject(ITEM_DEF_PATH);
		JsonObject modelNode = itemDef.getAsJsonObject("model");
		check(modelNode != null, "items/manual.json must contain a 'model' object");
		check("minecraft:model".equals(getString(modelNode, "type")),
			"items/manual.json model.type must be minecraft:model");
		check("solariamod:item/manual".equals(getString(modelNode, "model")),
			"items/manual.json model.model must be solariamod:item/manual");

		// 2. Item model JSON
		check(Files.isRegularFile(MODEL_PATH), "item model exists at " + MODEL_PATH);
		JsonObject modelJson = parseObject(MODEL_PATH);
		check("minecraft:item/generated".equals(getString(modelJson, "parent")),
			"models/item/manual.json parent must be minecraft:item/generated");
		JsonObject textures = modelJson.getAsJsonObject("textures");
		check(textures != null && "solariamod:item/manual".equals(getString(textures, "layer0")),
			"models/item/manual.json textures.layer0 must be solariamod:item/manual");

		// 3. Valid 16x16 RGBA PNG texture
		check(Files.isRegularFile(TEXTURE_PATH), "item texture exists at " + TEXTURE_PATH);
		BufferedImage texture = ImageIO.read(TEXTURE_PATH.toFile());
		check(texture != null, "textures/item/manual.png must decode as a valid PNG image");
		check(texture.getWidth() == 16 && texture.getHeight() == 16,
			"textures/item/manual.png must be 16x16, got " + texture.getWidth() + "x" + texture.getHeight());
		check(texture.getColorModel().hasAlpha(), "textures/item/manual.png must have an alpha channel");

		// 4. Language keys in en_us.json
		check(Files.isRegularFile(EN_US_LANG_PATH), "en_us.json exists at " + EN_US_LANG_PATH);
		JsonObject lang = parseObject(EN_US_LANG_PATH);
		checkNonBlankLangKey(lang, "item.solariamod.manual");
		checkNonBlankLangKey(lang, ManualItem.TOOLTIP_LINE_1_KEY);
		checkNonBlankLangKey(lang, ManualItem.TOOLTIP_LINE_2_KEY);
	}

	private static void verifyFirstJoinGrantDecision() {
		check(ManualSync.decideFirstJoinItemGrant(false, false) == FirstJoinItemAction.GRANT_AND_MARK,
			"fresh player without item must receive item and be marked");
		check(ManualSync.decideFirstJoinItemGrant(false, true) == FirstJoinItemAction.MARK_ONLY,
			"fresh player already holding item must skip granting and be marked");
		check(ManualSync.decideFirstJoinItemGrant(true, false) == FirstJoinItemAction.SKIP,
			"already-granted player without item (dropped/stored) must skip");
		check(ManualSync.decideFirstJoinItemGrant(true, true) == FirstJoinItemAction.SKIP,
			"already-granted player still holding item must skip");
		check(ManualSync.shouldAddToInventory(0), "slot 0 must allow inventory add");
		check(ManualSync.shouldAddToInventory(35), "slot 35 must allow inventory add");
		check(!ManualSync.shouldAddToInventory(-1), "full inventory (-1) must fall back to drop instead of add");
	}

	private static void verifyDeferredJoinQueue() {
		IntroHub.PendingJoinQueue queue = new IntroHub.PendingJoinQueue();
		UUID alice = UUID.randomUUID();
		UUID bob = UUID.randomUUID();
		UUID charlie = UUID.randomUUID();

		check(queue.size() == 0 && queue.drain().isEmpty(), "new PendingJoinQueue starts empty");
		queue.enqueue(null);
		check(queue.size() == 0, "null UUID is ignored");

		// Joining enqueues for the next END_SERVER_TICK instead of executing synchronously mid-placeNewPlayer.
		queue.enqueue(alice);
		queue.enqueue(bob);
		queue.enqueue(alice); // deduplicated
		queue.enqueue(charlie);
		check(queue.size() == 3, "PendingJoinQueue deduplicates repeated UUIDs");

		// Disconnect before next tick cancels the pending join cleanly.
		queue.cancel(bob);
		check(queue.size() == 2, "cancel removes disconnected player before tick drain");

		List<UUID> drained = queue.drain();
		check(drained.equals(List.of(alice, charlie)), "drain preserves FIFO order for remaining players");
		check(queue.size() == 0 && queue.drain().isEmpty(), "drain empties the queue for subsequent ticks");

		queue.enqueue(bob);
		queue.clear();
		check(queue.size() == 0, "clear removes all pending joins on server stop");
	}

	private static void checkPublicStaticFinal(Field field, Class<?> expectedType, String label) {
		int mods = field.getModifiers();
		check(Modifier.isPublic(mods) && Modifier.isStatic(mods) && Modifier.isFinal(mods),
			label + " must be public static final");
		check(field.getType() == expectedType,
			label + " must have type " + expectedType.getSimpleName() + ", got " + field.getType().getSimpleName());
	}

	private static JsonObject parseObject(Path path) throws IOException {
		JsonElement parsed = JsonParser.parseString(Files.readString(path, StandardCharsets.UTF_8));
		check(parsed != null && parsed.isJsonObject(), path + " must be a JSON object");
		return parsed.getAsJsonObject();
	}

	private static String getString(JsonObject obj, String key) {
		JsonElement el = obj.get(key);
		if (el == null || !el.isJsonPrimitive() || !el.getAsJsonPrimitive().isString()) {
			return null;
		}
		return el.getAsString();
	}

	private static void checkNonBlankLangKey(JsonObject lang, String key) {
		String val = getString(lang, key);
		check(val != null && !val.isBlank(), "en_us.json must contain non-blank string for '" + key + "'");
	}

	private static void check(boolean condition, String message) {
		if (!condition) {
			throw new AssertionError("Manual item check failed: " + message);
		}
		assertions++;
	}
}
