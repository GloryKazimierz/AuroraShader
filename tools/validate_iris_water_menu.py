"""Exercise Iris profile discovery, left/right menu navigation and all water preset switches."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from compile_glsl import ROOT, SHADERS
from validate_gpu import require, shader_digest
from validate_iris_water_patch import checked, prepare_java

JAVA = r'''import java.util.*;
import java.nio.file.*;
import com.google.common.collect.ImmutableList;
import com.google.gson.Gson;
import net.irisshaders.iris.shaderpack.include.*;
import net.irisshaders.iris.shaderpack.option.*;
import net.irisshaders.iris.shaderpack.option.values.*;
import net.irisshaders.iris.shaderpack.properties.ShaderProperties;

class WaterProfileMenu {
    static void check(boolean ok, String text) {
        if (!ok) throw new AssertionError(text);
    }

    public static void main(String[] args) throws Exception {
        Path shaders = Path.of(args[0]);
        var roots = ImmutableList.<AbsolutePackPath>builder();
        try (var paths = Files.list(shaders)) {
            paths.map(p -> p.getFileName().toString()).sorted()
                 .filter(p -> p.matches(".*\\.(vsh|fsh|csh)"))
                 .forEach(p -> roots.add(AbsolutePackPath.fromAbsolutePath("/" + p)));
        }
        var graph = new IncludeGraph(shaders, roots.build(), false);
        check(graph.getFailures().isEmpty(), "Unresolved pack includes");
        var pack = new ShaderPackOptions(graph, Map.of());
        var options = pack.getOptionSet();
        var defaults = pack.getOptionValues();
        var properties = new ShaderProperties(Files.readString(shaders.resolve("shaders.properties")), pack, List.of());
        check(Collections.frequency(properties.getMainScreenOptions().orElseThrow(), "<profile>") == 1,
              "Profile selector missing on the root settings screen");
        var profiles = ProfileSet.fromTree(properties.getProfiles(), options);
        var entries = new LinkedHashMap<String, Profile>();
        profiles.forEach(entries::put);
        check(entries.size() == 8 && profiles.size() == 8, "Expected eight Iris profiles");
        var start = profiles.scan(options, defaults).current.orElseThrow();
        check(start.name.equals("BALANCED"), "Unexpected default " + start.name);
        var high = entries.get("WATER_HIGH");
        var expected = new HashMap<>(high.optionValues);
        expected.putAll(Map.of("WATER_FFT", "1", "WATER_BODY", "4", "WATER_BIOLUMINESCENCE", "1",
                               "WATER_AURORA_REFLECTION", "1"));
        String filter = "WATER_AURORA_FILTER";
        check(options.getStringOptions().containsKey(filter) && defaults.getStringValueOrDefault(filter).equals("0"),
              "Angular filtering must be a manual option with default 0");
        int filterChecks = 0;
        String streaks = "WATER_FALLING_STREAKS";
        check(options.getStringOptions().containsKey(streaks) && defaults.getStringValueOrDefault(streaks).equals("2"),
              "Falling water intensity missing from Iris or unexpected default");
        int streakChecks = 0;
        String impact = "WATER_IMPACT_FOAM";
        check(options.getStringOptions().containsKey(impact) && defaults.getStringValueOrDefault(impact).equals("0"),
              "Impact foam must be a manual option with default 0");
        int impactChecks = 0;
        String ripples = "WATER_IMPACT_RIPPLES";
        check(options.getStringOptions().containsKey(ripples) &&
              defaults.getStringValueOrDefault(ripples).equals("0"), "Expected standard ripple default off");
        expected.put(ripples, "1");
        int rippleChecks = 0;
        var pages = properties.getSubScreenOptions();
        check(properties.getMainScreenOptions().orElseThrow().contains("[WATER]") &&
              pages.getOrDefault("WATER", List.of()).contains("[WATER_MOTION]") &&
              Collections.frequency(pages.getOrDefault("WATER_MOTION", List.of()), impact) == 1,
              "Impact foam is unreachable through Water > Water Motion");

        check(Collections.frequency(pages.getOrDefault("WATER_MOTION", List.of()), ripples) == 1,
              "Ripple option is unreachable through Water > Water Motion");
        check(expected.equals(entries.get("WATER_AURORA").optionValues), "Coast inheritance differs");

        var transitions = new LinkedHashMap<String, List<String>>();
        for (var source : entries.values()) {
            var base = defaults.mutableCopy();
            base.addAll(source.optionValues);
            check(profiles.scan(options, base).current.orElseThrow() == source, source.name);
            var recognized = new ArrayList<String>();
            for (var target : entries.values()) {
                var pending = base.mutableCopy();
                // Iris.queueShaderPackOptionsFromProfile puts only the selected keys in the queue.
                pending.addAll(target.optionValues);
                var result = profiles.scan(options, pending).current.orElseThrow();
                check(result == target && target.matches(options, pending), source.name + " -> " + target.name);
                String rippleValue = target.name.equals("WATER_AURORA") ? "1" : "0";
                check(rippleValue.equals(target.optionValues.get(ripples)) &&
                      rippleValue.equals(pending.getStringValueOrDefault(ripples)),
                      "Preset did not apply its ripple level: " + target.name);
                var custom = pending.mutableCopy();
                custom.addAll(Map.of(ripples, rippleValue.equals("0") ? "1" : "0"));
                check(profiles.scan(options, custom).current.isEmpty(),
                      "Opposite ripple level unexpectedly matches a preset: " + target.name);
                custom.addAll(target.optionValues);
                check(profiles.scan(options, custom).current.orElseThrow() == target &&
                      rippleValue.equals(custom.getStringValueOrDefault(ripples)), "Preset did not restore ripples");
                ++rippleChecks;
                for (String value : List.of("0", "1")) {
                    var manual = base.mutableCopy();
                    manual.addAll(Map.of(filter, value));
                    manual.addAll(target.optionValues);
                    check(value.equals(manual.getStringValueOrDefault(filter)) &&
                          profiles.scan(options, manual).current.orElseThrow() == target,
                          "Manual filter lost in " + source.name + " -> " + target.name);
                    ++filterChecks;
                    var contact = base.mutableCopy();
                    contact.addAll(Map.of(impact, value));
                    contact.addAll(target.optionValues);
                    check(value.equals(contact.getStringValueOrDefault(impact)) &&
                          profiles.scan(options, contact).current.orElseThrow() == target,
                          "Manual impact foam lost in " + source.name + " -> " + target.name);
                    ++impactChecks;
                }
                for (String value : List.of("0", "1", "2", "3")) {
                    var manual = base.mutableCopy();
                    manual.addAll(Map.of(streaks, value));
                    manual.addAll(target.optionValues);
                    check(value.equals(manual.getStringValueOrDefault(streaks)) &&
                          profiles.scan(options, manual).current.orElseThrow() == target,
                          "Falling water intensity lost in " + source.name + " -> " + target.name);
                    ++streakChecks;
                }
                recognized.add(result.name);
            }
            transitions.put(source.name, recognized);
        }
        var cycles = new LinkedHashMap<String, List<String>>();
        for (boolean forward : List.of(true, false)) {
            var pending = defaults.mutableCopy();
            var cycle = new ArrayList<String>();
            for (int i = 0; i < entries.size(); ++i) {
                var scan = profiles.scan(options, pending);
                var current = scan.current.orElseThrow();
                check(!cycle.contains(current.name), "Menu cycle repeated early");
                cycle.add(current.name);
                var target = forward ? scan.next : scan.previous;
                pending.addAll(target.optionValues);
                check(profiles.scan(options, pending).current.orElseThrow() == target, "Menu action mismatch");
            }
            check(profiles.scan(options, pending).current.orElseThrow() == start, "Menu cycle did not wrap");
            cycles.put(forward ? "next" : "previous", cycle);
        }
        var report = new LinkedHashMap<String, Object>();
        report.put("default", start.name);
        report.put("manual_filter_transitions", filterChecks);
        report.put("manual_falling_intensity_transitions", streakChecks);
        report.put("manual_impact_foam_transitions", impactChecks);
        report.put("preset_ripple_custom_and_restore", rippleChecks);
        report.put("ripple_option_path", List.of("WATER", "WATER_MOTION", ripples));
        report.put("impact_option_path", List.of("WATER", "WATER_MOTION", impact));
        report.put("boolean_options", options.getBooleanOptions().size());
        report.put("string_options", options.getStringOptions().size());
        report.put("menu_cycles", cycles);
        report.put("recognized_transitions", transitions);
        report.put("aurora_options", new TreeMap<>(expected));
        Files.writeString(Path.of(args[1]), new Gson().toJson(report));
        if (args.length > 2) {
            var registered = new LinkedHashMap<String,Object>();
            registered.put("boolean_names", new TreeSet<>(options.getBooleanOptions().keySet()));
            registered.put("string_names", new TreeSet<>(options.getStringOptions().keySet()));
            registered.put("main", properties.getMainScreenOptions().orElseThrow());
            registered.put("pages", new TreeMap<>(properties.getSubScreenOptions()));
            Files.writeString(Path.of(args[2]), new Gson().toJson(registered));
        }

    }
}
'''


def compare_menu_access(previous, current, prior_results, results):
    require(previous["main"] == current["main"] and previous["pages"] == current["pages"],
            "Iris root/subscreen contents or ordering changed")
    require(previous["string_names"] == current["string_names"], "Registered string option names changed")
    stable = set(prior_results) - {"boolean_options"}
    require(prior_results.keys() == results.keys() and all(prior_results[k] == results[k] for k in stable),
            "Iris profile selection, option defaults or menu transitions changed")
    added = sorted(set(current["boolean_names"]) - set(previous["boolean_names"]))
    removed = sorted(set(previous["boolean_names"]) - set(current["boolean_names"]))
    pending, visited, reachable = ["@root"], set(), set()
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        for item in (current["main"] if name == "@root" else current["pages"][name]):
            require(item != "*", "A wildcard page needs Iris wildcard expansion to establish option visibility")
            if item.startswith("[") and item.endswith("]"):
                pending.append(item[1:-1])
            else:
                reachable.add(item)
    require(not reachable.intersection(added + removed), "A reachable Iris boolean changed")
    return dict(main_and_all_subscreen_contents_exact=True, registered_boolean_added=added,
                registered_boolean_removed=removed, reachable_changed_booleans=sorted(reachable.intersection(added+removed)),
                reached_menu_pages=sorted(visited-{"@root"}), registered_boolean_counts=[len(previous["boolean_names"]),
                                                                                       len(current["boolean_names"])])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iris-jar', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--reference-shaders', type=Path, help='Compare with a prior water-ripple shader tree and verify every player-facing menu')
    args = parser.parse_args()
    target = (ROOT / args.report).resolve()
    require(ROOT.resolve() in target.parents and not target.exists(), 'Use a fresh project report')
    digest = shader_digest()
    with TemporaryDirectory(dir=ROOT.parent, prefix='aurora-iris-menu-') as folder:
        work = Path(folder)
        cp, iris = prepare_java(work, args.iris_jar)
        source = work / 'WaterProfileMenu.java'
        output = work / 'menu.json'
        source.write_text(JAVA, encoding='utf8')
        checked(['javac', '-J-XX:-UsePerfData', '-J-Djava.io.tmpdir=' + str(work), '-proc:none',
                 '-cp', cp, '-d', work, source], work)
        launch = ['java', '-XX:-UsePerfData', '-Djava.io.tmpdir=' + str(work), '-cp', cp, 'WaterProfileMenu']
        inventory = work/'current-options.json'
        checked([*launch, SHADERS, output, *([inventory] if args.reference_shaders else [])], work)
        data = json.loads(output.read_text(encoding='utf8'))
        if args.reference_shaders:
            old_menu, old_inventory = work/'reference-menu.json', work/'reference-options.json'
            checked([*launch, args.reference_shaders.resolve(), old_menu, old_inventory], work)
            data.update(compare_menu_access(json.loads(old_inventory.read_text(encoding='utf8')),
                                            json.loads(inventory.read_text(encoding='utf8')),
                                            json.loads(old_menu.read_text(encoding='utf8')), data))
    require(digest == shader_digest(), 'Shaders changed during profile checks')
    data.update(ok=True, shader_sha256=digest, iris=iris,
                scope='Installed Iris include graph, shader option discovery, profile parsing, inheritance, '
                      'menu next/previous and matching. Profile values applied through MutableOptionValues; '
                      'no Minecraft window or settings file writes.')
    with target.open('x', encoding='utf8') as stream:
        json.dump(data, stream, indent=2)
    print('PASS 64 installed Iris profile transitions and two full menu cycles')


if __name__ == '__main__':
    main()
