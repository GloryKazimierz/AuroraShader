import it.unimi.dsi.fastutil.ints.Int2ObjectLinkedOpenHashMap;
import it.unimi.dsi.fastutil.objects.Object2IntMap;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Properties;
import java.util.ArrayList;
import java.util.List;
import net.irisshaders.iris.shaderpack.materialmap.*;
import net.minecraft.*;

public class WaterMaterialProbe {
    static Object2IntMap<class_2680> ids(String ordinary, String falling) {
        var groups = new Int2ObjectLinkedOpenHashMap<List<BlockEntry>>();
        if (!ordinary.isEmpty()) groups.put(10001, entries(ordinary));
        if (!falling.isEmpty()) groups.put(10006, entries(falling));
        return BlockMaterialMapping.createBlockStateIdMap(groups, new Int2ObjectLinkedOpenHashMap<>());
    }

    static List<BlockEntry> entries(String line) {
        var entries = new ArrayList<BlockEntry>();
        for (String token : line.trim().split("\\s+")) entries.add((BlockEntry) BlockEntry.parse(token));
        return entries;
    }

    static String levels(int lo, int hi) {
        var tokens = new ArrayList<String>();
        for (int i=lo; i<=hi; ++i) tokens.add("minecraft:water:level="+i);
        return String.join(" ", tokens);
    }

    public static void main(String[] args) {
        // Registry bootstrapping redirects the process streams into the game logger.
        // Keep the caller's streams so failed controls reach the offline test output.
        PrintStream errors = System.err;
        try {
            check(args, System.out);
        } catch (Exception | AssertionError problem) {
            problem.printStackTrace(errors);
            System.exit(1);
        }
    }

    static void check(String[] args, PrintStream output) throws Exception {
        // Only registry initialization. No client, server, world, loader or rendering loop.
        class_155.method_36208();
        class_2966.method_12851();
        var config = new Properties();
        try (var reader = Files.newBufferedReader(Path.of(args[0]), StandardCharsets.UTF_8)) {
            config.load(reader);
        }
        String ordinary = config.getProperty("block.10001");
        String falling = config.getProperty("block.10006");
        if (ordinary == null || falling == null) throw new AssertionError("expected both water selectors");
        var proposed = ids(ordinary, falling);
        var regularOnly = ids(ordinary, "");
        var fallingOnly = ids("", falling);
        var current = ids("minecraft:water", "");
        var comma = ids("minecraft:water:level=0,1,2,3,4,5,6,7", "minecraft:water:level=8,9,10,11,12,13,14,15");
        var overlap = ids("minecraft:water", levels(8,15));
        output.println("input,fluid_amount,fluid_falling,render_level,original_id,proposed_id,comma_id,overlap_id");
        for (int level=0; level<16; ++level) {
            var cell = class_2246.field_10382.method_9564().method_11657(class_2404.field_11278, level);
            int ordinaryRaw = regularOnly.getInt(cell);
            int fallingRaw = fallingOnly.getInt(cell);
            if (ordinaryRaw != (level < 8 ? 10001 : -1) || fallingRaw != (level < 8 ? -1 : 10006))
                throw new AssertionError("selectors missing or overlapping on raw level " + level);
            var fluid = cell.method_26227();
            var render = fluid.method_15759();
            boolean falls = fluid.method_11654(class_3609.field_15902);
            int seen = render.method_11654(class_2404.field_11278);
            int id = proposed.getInt(render);
            if (seen != Math.min(8,level) || falls != (level>=8) || id != (level>=8 ? 10006 : 10001)
                 || comma.getInt(render) != -1 || current.getInt(render) != 10001 || overlap.getInt(render) != 10001)
                throw new AssertionError("unexpected selector/renderer at raw level "+level);
            output.printf("%d,%d,%s,%d,%d,%d,%d,%d%n", level,fluid.method_15761(),falls,seen,
                          current.getInt(render),id,comma.getInt(render),overlap.getInt(render));
        }
        for (String name : List.of("glass","glass_pane","tinted_glass","ice","packed_ice","slime_block","lava","oak_slab")) {
            var key = class_2960.method_60655("minecraft",name);
            var block = class_7923.field_41175.method_10223(key).orElseThrow().comp_349();
            var state = block.method_9564();
            int model = proposed.getInt(state);
            int fluid = proposed.getInt(state.method_26227().method_15759());
            if (fluid != -1 || model != -1) throw new AssertionError(name);
            output.printf("control,%s,%d,%d%n",name,model,fluid);
            if (name.equals("oak_slab")) {
                var wet = state.method_11657(class_2741.field_12508,true);
                int wetModel = proposed.getInt(wet);
                int wetFluid = proposed.getInt(wet.method_26227().method_15759());
                if (wetModel != -1 || wetFluid != 10001) throw new AssertionError("waterlogged slab");
                output.printf("control,waterlogged_oak_slab,%d,%d%n",wetModel,wetFluid);
            }
        }
    }
}
