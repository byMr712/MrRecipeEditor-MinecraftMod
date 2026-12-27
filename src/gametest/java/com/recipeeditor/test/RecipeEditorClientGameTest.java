package com.recipeeditor.test;

import com.recipeeditor.client.gui.RecipeEditorScreen;
import com.recipeeditor.config.CustomRecipeData;
import com.recipeeditor.config.RecipeEditorConfig;
import com.recipeeditor.config.RecipeTypeEnum;
import net.fabricmc.fabric.api.client.gametest.v1.FabricClientGameTest;
import net.fabricmc.fabric.api.client.gametest.v1.TestInput;
import net.fabricmc.fabric.api.client.gametest.v1.context.ClientGameTestContext;
import net.fabricmc.fabric.api.client.gametest.v1.context.TestSingleplayerContext;

/**
 * End-to-end Client GameTest exercising RecipeEditorScreen both on the title screen
 * (verifying component binding guard with no world loaded) and inside a live singleplayer world.
 */
public class RecipeEditorClientGameTest implements FabricClientGameTest {

    @Override
    public void runTest(ClientGameTestContext ctx) {
        TestInput input = ctx.getInput();
        input.resizeWindow(1600, 900);

        ctx.runOnClient(mc -> {
            mc.options.guiScale().set(3);
            mc.resizeDisplay();
        });
        ctx.waitTicks(20);

        // -------------------------------------------------------------
        // Phase 1: Title Screen / Main Menu safety check
        // -------------------------------------------------------------
        ctx.runOnClient(mc -> {
            mc.setScreen(new RecipeEditorScreen(mc.screen));
        });
        ctx.waitTicks(15);
        ctx.takeScreenshot("01_title_screen_recipe_editor");

        ctx.runOnClient(mc -> {
            if (!(mc.screen instanceof RecipeEditorScreen)) {
                throw new AssertionError("Expected RecipeEditorScreen on Title Screen, got: " + mc.screen);
            }
            mc.screen.onClose();
        });
        ctx.waitTicks(10);

        // -------------------------------------------------------------
        // Phase 2: In-Game Singleplayer Live Workflow
        // -------------------------------------------------------------
        try (TestSingleplayerContext sp = ctx.worldBuilder()
                .setUseConsistentSettings(false)
                .adjustSettings(s -> s.setAllowCommands(true))
                .create()) {

            ctx.waitTicks(40);
            sp.getServer().runCommand("time set day");
            sp.getServer().runCommand("difficulty peaceful");
            sp.getServer().runCommand("gamemode creative @a");
            ctx.waitTicks(40);

            // Open Recipe Editor inside the live game
            ctx.runOnClient(mc -> {
                mc.setScreen(new RecipeEditorScreen(null));
            });
            ctx.waitTicks(15);
            ctx.takeScreenshot("02_ingame_recipe_editor");

            // Verify live screen state and inject a custom test recipe
            CustomRecipeData testCraft = new CustomRecipeData();
            testCraft.resultItemId = "minecraft:diamond";
            testCraft.resultCount = 5;
            testCraft.type = RecipeTypeEnum.SHAPED_CRAFTING;
            testCraft.patternSlots[0] = "minecraft:dirt";
            testCraft.patternSlots[1] = "minecraft:dirt";

            RecipeEditorConfig.getInstance().addOrUpdateRecipe(testCraft);
            RecipeEditorConfig.getInstance().save();

            ctx.waitTicks(10);
            ctx.takeScreenshot("03_ingame_recipe_editor_custom_recipe");

                        // Reload from disk to verify atomic JSON persistence
            RecipeEditorConfig.reloadLocal();
            ctx.runOnClient(mc -> {
                if (!RecipeEditorConfig.getInstance().hasCustomRecipe("minecraft:diamond")) {
                    throw new AssertionError("Custom recipe for diamond did not survive reloadLocal()!");
                }
                if (mc.screen != null) {
                    mc.screen.onClose();
                }
            });
            ctx.waitTicks(20);

            // Run on server thread via execute() + waitTick() so gametest thread sync never deadlocks
            net.minecraft.server.MinecraftServer server = ctx.computeOnClient(mc -> mc.getSingleplayerServer());
            if (server == null) {
                throw new AssertionError("Integrated MinecraftServer was null during live gametest!");
            }
            java.util.concurrent.atomic.AtomicBoolean done = new java.util.concurrent.atomic.AtomicBoolean(false);
            java.util.concurrent.atomic.AtomicReference<Throwable> err = new java.util.concurrent.atomic.AtomicReference<>();
            server.execute(() -> {
                try {
                    verifyLiveRecipeManager(server);
                } catch (Throwable t) {
                    err.set(t);
                } finally {
                    done.set(true);
                }
            });
            for (int i = 0; i < 40 && !done.get(); i++) {
                ctx.waitTick();
            }
            if (!done.get()) {
                throw new AssertionError("Timed out waiting for live RecipeManager verification on server thread!");
            }
            if (err.get() != null) {
                throw new AssertionError("Live RecipeManager verification failed", err.get());
            }

            ctx.takeScreenshot("04_ingame_world_after_recipe_save");

            // Clean up custom recipe
            RecipeEditorConfig.getInstance().removeRecipe(testCraft);
            RecipeEditorConfig.getInstance().save();
            ctx.waitTicks(5);
        }

        System.out.println("[RecipeEditorClientGameTest] Complete client gametest workflow PASSED!");
    }

    private static CustomRecipeData makeRecipe(RecipeTypeEnum type, String resultId, int count, String... slots) {
        CustomRecipeData r = new CustomRecipeData();
        r.type = type;
        r.resultItemId = resultId;
        r.resultCount = count;
        for (int i = 0; i < slots.length && i < 9; i++) {
            r.patternSlots[i] = slots[i];
        }
        return r;
    }

    private static void verifyLiveRecipeManager(net.minecraft.server.MinecraftServer server) {
        net.minecraft.server.level.ServerLevel level = server.overworld();
        net.minecraft.world.item.crafting.RecipeManager rm = server.getRecipeManager();
        RecipeEditorConfig cfg = RecipeEditorConfig.getInstance();

        CustomRecipeData smelt = makeRecipe(RecipeTypeEnum.SMELTING, "minecraft:emerald", 1, "minecraft:dirt");
        CustomRecipeData blast = makeRecipe(RecipeTypeEnum.BLASTING, "minecraft:gold_ingot", 1, "minecraft:dirt");
        CustomRecipeData smoke = makeRecipe(RecipeTypeEnum.SMOKING, "minecraft:cooked_beef", 1, "minecraft:dirt");
        CustomRecipeData stonecut = makeRecipe(RecipeTypeEnum.STONECUTTING, "minecraft:obsidian", 1, "minecraft:dirt");
        CustomRecipeData campfire = makeRecipe(RecipeTypeEnum.CAMPFIRE_COOKING, "minecraft:bread", 1, "minecraft:dirt");
        CustomRecipeData smith = makeRecipe(RecipeTypeEnum.SMITHING, "minecraft:netherite_ingot", 1,
                "minecraft:air", "minecraft:iron_ingot", "minecraft:coal");
        CustomRecipeData override = makeRecipe(RecipeTypeEnum.SHAPED_CRAFTING, "minecraft:crafting_table", 1,
                "minecraft:air");
        override.overrideExisting = true;
        override.overriddenId = "minecraft:crafting_table";

        java.util.List<CustomRecipeData> added = java.util.List.of(smelt, blast, smoke, stonecut, campfire, smith, override);
        try {
            for (CustomRecipeData r : added) cfg.addOrUpdateRecipe(r);
            net.minecraft.world.item.crafting.CraftingInput dirtPair = net.minecraft.world.item.crafting.CraftingInput.of(2, 1,
                    java.util.List.of(new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.DIRT),
                            new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.DIRT)));
            net.minecraft.world.item.crafting.SingleRecipeInput dirtSingle = new net.minecraft.world.item.crafting.SingleRecipeInput(
                    new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.DIRT));
            net.minecraft.world.item.crafting.SmithingRecipeInput smithIn = new net.minecraft.world.item.crafting.SmithingRecipeInput(
                    net.minecraft.world.item.ItemStack.EMPTY,
                    new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.IRON_INGOT),
                    new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.COAL));

            assertCustomMatch(rm.getRecipeFor(net.minecraft.world.item.crafting.RecipeType.CRAFTING, dirtPair, level), "CRAFTING");
            assertCustomMatch(rm.getRecipeFor(net.minecraft.world.item.crafting.RecipeType.SMELTING, dirtSingle, level), "SMELTING");
            assertCustomMatch(rm.getRecipeFor(net.minecraft.world.item.crafting.RecipeType.BLASTING, dirtSingle, level), "BLASTING");
            assertCustomMatch(rm.getRecipeFor(net.minecraft.world.item.crafting.RecipeType.SMOKING, dirtSingle, level), "SMOKING");
            assertCustomMatch(rm.getRecipeFor(net.minecraft.world.item.crafting.RecipeType.STONECUTTING, dirtSingle, level), "STONECUTTING");
            assertCustomMatch(rm.getRecipeFor(net.minecraft.world.item.crafting.RecipeType.CAMPFIRE_COOKING, dirtSingle, level), "CAMPFIRE_COOKING");
            assertCustomMatch(rm.getRecipeFor(net.minecraft.world.item.crafting.RecipeType.SMITHING, smithIn, level), "SMITHING");

            net.minecraft.world.item.crafting.CraftingInput planks2x2 = net.minecraft.world.item.crafting.CraftingInput.of(2, 2, java.util.List.of(
                    new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.OAK_PLANKS),
                    new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.OAK_PLANKS),
                    new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.OAK_PLANKS),
                    new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.OAK_PLANKS)));
            if (rm.getRecipeFor(net.minecraft.world.item.crafting.RecipeType.CRAFTING, planks2x2, level).isPresent()) {
                throw new AssertionError("Overridden vanilla crafting_table recipe should be suppressed!");
            }
        } finally {
            for (CustomRecipeData r : added) cfg.removeRecipe(r);
        }

        net.minecraft.world.item.crafting.CraftingInput planks2x2 = net.minecraft.world.item.crafting.CraftingInput.of(2, 2, java.util.List.of(
                new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.OAK_PLANKS),
                new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.OAK_PLANKS),
                new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.OAK_PLANKS),
                new net.minecraft.world.item.ItemStack(net.minecraft.world.item.Items.OAK_PLANKS)));
        if (rm.getRecipeFor(net.minecraft.world.item.crafting.RecipeType.CRAFTING, planks2x2, level).isEmpty()) {
            throw new AssertionError("Vanilla crafting_table recipe was not restored after removing override!");
        }
    }

    private static void assertCustomMatch(java.util.Optional<? extends net.minecraft.world.item.crafting.RecipeHolder<?>> match, String label) {
        if (match.isEmpty()) {
            throw new AssertionError("Expected live custom " + label + " recipe match from RecipeManager!");
        }
        String ns = match.get().id().identifier().getNamespace();
        if (!"recipeeditor".equals(ns)) {
            throw new AssertionError("Expected namespace 'recipeeditor' for " + label + ", got '" + ns + "'");
        }
    }
}