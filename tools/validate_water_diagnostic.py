"""Production diagnostic scheduling and unchanged normal/legacy stages."""
import hashlib,json,re
import subprocess
from functools import lru_cache
from io import BytesIO
from zipfile import ZipFile
from itertools import product
from compile_glsl import ROOT,SHADERS,expand

# These are the only two existing diagnostic snapshots compiled with FFT.
# Keep pre-centering, centered and swell signatures independently verifiable.
# Read archived inputs directly instead of editing the selected GLSL backwards.
PRE_CENTER = '8b5ab3e4f2f496ab680a0c50dd3f6e73b3480496'
PRE_SWELL = '983975e659b16c7329af5b982f3a496951ca3349'
SWELL_STAGES = {
    'gbuffers_water.fsh': '85792f8d7decac829b3ea0d92b9ec21087934b4bb76c61c74c5537aad199c0d7',
    'composite1.fsh': '29c97d1dea8090fb302ec399d86e7c11c22b54379d243fe70a212084ce221c2d',
}
CENTERED_STAGES = {
    'gbuffers_water.fsh': '35beba7f1145f05af56d3111c385c5e7efd38a87bf0257b90802b4825edc63eb',
    'composite1.fsh': '150f142a2c206c12ef440ac37e489db0fba3d077662296c22178c5349a97f7d4',
}


# Preserve both pre-shore signatures (with and without FFT) as well as
# the original independent checks below. Only the foam resolve changed.
PRE_SHORE = '814b42e636b20e6f9c34fd4732efd237b0baabb7'
SHORE_RESOLVES = {
    "242f8f16a4f023bd9bcbaf057916d13d6c18f2e37b6532cdef5eae0b204dc4a8": "58301e2b13934669cfead5ef10ba4ebdddee094c9d15922cab2d9747f3975b15",
    "29c97d1dea8090fb302ec399d86e7c11c22b54379d243fe70a212084ce221c2d": "88842b9df1a2ef2a0eb028772f1cb231dc13c6d4548e782fc52b07716e7898c7"
}


PRE_BREAKUP = 'f58b8b12189a004778a12990f8236c9934c0fd38'
BREAKUP_RESOLVES = {
    "58301e2b13934669cfead5ef10ba4ebdddee094c9d15922cab2d9747f3975b15": "c388e1b464590bd9939a6a6c043ac7564aa9a9c289638b5fedb3d34fe46475de",
    "88842b9df1a2ef2a0eb028772f1cb231dc13c6d4548e782fc52b07716e7898c7": "c3ff3ffc093e89870136d8456d1459171e7ead0281b5e9cb728db113e3efc409"
}


PRE_CLOCK = '5425d4fc558e79a98df87243913b9b48501ee85d'
CLOCK_RESOLVES = {
    "c388e1b464590bd9939a6a6c043ac7564aa9a9c289638b5fedb3d34fe46475de": "ad0cdffa123ab9871473c37d3cc7b248a301a9ead066da18766746721cee7cad",
    "c3ff3ffc093e89870136d8456d1459171e7ead0281b5e9cb728db113e3efc409": "a44fe986e13d4c72df1f8f09584911475cb4db53c5c6485dcce0cc0a4945b64d"
}


# Each saved fingerprint must match both the archived source and the next
# revision. Walk newest to oldest before replaying the original snapshot.
FOAM_STAGES = (
    (PRE_CLOCK, CLOCK_RESOLVES),
    (PRE_BREAKUP, BREAKUP_RESOLVES),
    (PRE_SHORE, SHORE_RESOLVES),
)


PRE_DIAGONAL = 'fff41ab830a07f13d8971d82444709cc512db305'
DIAGONAL_CAPTURES = {
    "0028696b13c1ffa0b6a17f537aee26a49226f662df550699c9482929af5ee1c7": "1c840d996a7df83f17f642df124d6e8cd254fba4cfeeff2f22f44a13beaa716f",
    "85792f8d7decac829b3ea0d92b9ec21087934b4bb76c61c74c5537aad199c0d7": "33a8b4db047337be28d58bb55f33d146927f3f0b4b85d25fa98bdc73a4ef2c7d"
}


PRE_SLOPE = '727a98a056f19b5111f7eafff55c8d36e1570dba'
SLOPE_STAGES = {
    "ad0cdffa123ab9871473c37d3cc7b248a301a9ead066da18766746721cee7cad": "318c577cbda1f12e1b3c7b86965c85fc11b2b3cf4cd25c87a20149be5bbdadee",
    "1c840d996a7df83f17f642df124d6e8cd254fba4cfeeff2f22f44a13beaa716f": "aaf1f5b4acefad69d8060f3c7894ede3e05f1a99c98e7d921c530d2512bbc3f3",
    "33a8b4db047337be28d58bb55f33d146927f3f0b4b85d25fa98bdc73a4ef2c7d": "c0ae1747289c7581092cc3dd7546866c2b36f983afc6bb57e04c2205bf46bad3",
    "a44fe986e13d4c72df1f8f09584911475cb4db53c5c6485dcce0cc0a4945b64d": "2624a7707973ae9809fe6e89aa5654cdd3b90f8046e9e0e5075c8552d6793b38"
}


PRE_REFLECTION = '465a4b10d5df85c6cebb7d164705ee33b9b52035'
REFLECTION_STAGES = {
    "318c577cbda1f12e1b3c7b86965c85fc11b2b3cf4cd25c87a20149be5bbdadee": "f82e6a30331e7b325fa5c1eb0ad5c2c7df79d7fd4c5ac829659acb80619d3e8b",
    "aaf1f5b4acefad69d8060f3c7894ede3e05f1a99c98e7d921c530d2512bbc3f3": "6eba573c3cd9f408fe414b3da18a5216625f3d8d91b10a64466c45e0d4956320",
    "c0ae1747289c7581092cc3dd7546866c2b36f983afc6bb57e04c2205bf46bad3": "3de4b32ed00e88ee136e0cc91d202a4e09d4811b543ee1ce1c252ad7bee65181",
    "2624a7707973ae9809fe6e89aa5654cdd3b90f8046e9e0e5075c8552d6793b38": "a3cde443e8541c42cefd60b90b53ea4a10d73c644d895f5a2da1cafdaf7c3a34"
}


# Only the two active reflected footprint snapshots change. Verify
# 3dbc280 independently before walking the earlier grazing/water chain.
PRE_REFLECTION_EDGE = '3dbc280f64181789884db92c2a9e4b7f03641fdd'
REFLECTION_EDGE_STAGES = {
    "3cf8c924ed82904068b16985a62d71b81e6e7135c80fcc6b1535a2d52044bc7c": "1a8ec708cebfd7ee073d78d3ca0b97744bd6a2c15d03d29404a61be52c55ed15",
    "b225f24e644b7eff50d87756a3feb510bbb9c5858f8bb38b0ed13ad4625db5a9": "9503d53be3950143ccd8aa4adff3ca55788ac478f11956ba8d57ceef8cc3e228"
}


# The sky window joins four programs. Only the resolve has a second
# (FFT) snapshot. Check the full chain before replaying earlier optics.
PRE_GRAZING = '477d5497e930644c5ec95e359796cd2553b836a5'
GRAZING_STAGES = {
    "composite1.fsh": {
        "3b038ad9f46acd5fbbb3e4a575c6867838f5c43f18529642e7e37127ceadf360": "3cf8c924ed82904068b16985a62d71b81e6e7135c80fcc6b1535a2d52044bc7c",
        "7ac548b7f9f443fac2062c9b92c6480b3a2ad0d3ab46db118d68c2dd898bf8cc": "b225f24e644b7eff50d87756a3feb510bbb9c5858f8bb38b0ed13ad4625db5a9"
    },
    "gbuffers_water.fsh": {
        "165d44cb47eed4b4a203ab4b0df0fed8d0f203dc550268137d5dfac830ca8432": "4a8abd6e749a97b0af6f2244d3fb1ede9e31a7ffa4957139fae0c14526ce1a1b",
        "396f93ddb3e9647f4e446a3edfb09fcba48596880fd388a30cb2582d903e8c62": "03c2ffc1e9d7fb7809285823682c06c8f87e908d5c37185d29f8cdbb7d1de7ed"
    }
}

PRE_INTERNAL = '9cb6d457361fb417fac1f46325021696f57aa6f4'
INTERNAL_STAGES = {
    "a9b6f17a04d9c87360afebba58403bc90623e91fbb67f0721d78c4cf898bd269": "3b038ad9f46acd5fbbb3e4a575c6867838f5c43f18529642e7e37127ceadf360",
    "faed22b90d0d45edd5cff755c1c4f95d42c9ae822575e0d5e9262ab69626b4fb": "7ac548b7f9f443fac2062c9b92c6480b3a2ad0d3ab46db118d68c2dd898bf8cc"
}

PRE_WINDOW = '0689ff45a68f0494b7b55c932245457500971203'
WINDOW_STAGES = {
    "gbuffers_skybasic.fsh": {
        "366ac4ebb1754923046af38acb1f15cc3fd1df3a6862ae8ca298d253cb330656": "af733030be28c9fbc333c21e361a8c6cb03963f56c8eff6a2bdd46b961cd25f9"
    },
    "deferred.fsh": {
        "03bfa479f828865b4249a49d959364180dcb250ce9ab9c48b5a47455521c31c1": "a34c8c23bd9124d2e6b1a132c1432f6722eadb95673b26e8cbeb5fa407110394"
    },
    "composite.fsh": {
        "614001376cabfd43b189d9dabaad5894d299c59fdd9ce1b60050b6b1e7bedc68": "fdee05968ebcfb640a2632b3168e02ce75b8b2ff2abcdbf6892f244b38fa2957"
    },
    "composite1.fsh": {
        "4df36bb20dcb57011b25e57c3484a014b454a5bea863017dcc4233ed2608e608": "a9b6f17a04d9c87360afebba58403bc90623e91fbb67f0721d78c4cf898bd269",
        "5377e9f49148c23c7a6b7b49aa9f36bdb8f1b2600b02468e4ae645104271845f": "faed22b90d0d45edd5cff755c1c4f95d42c9ae822575e0d5e9262ab69626b4fb"
    }
}


PRE_EXIT_FADE = '402408f5c3ab56cbbc189d76a8f988d074e47c6a'
EXIT_FADE_STAGES = {
    "28c84f1721b9bb1f87070f6fd802c8f7a4bbea9ae0906f873db30bd142cd4468": "4df36bb20dcb57011b25e57c3484a014b454a5bea863017dcc4233ed2608e608",
    "0460daed7dc8fac7c6024d91c611f232d475a2ffaa1d0c63958a663b35309907": "5377e9f49148c23c7a6b7b49aa9f36bdb8f1b2600b02468e4ae645104271845f"
}


PRE_POOL = '33c98ff1cfcb4eb4755ed29824d8636bee9b1043'
POOL_STAGES = {
    "3a18a3c40ef52b254e075ba9d8826b20830a469d9c8816e61c0280b4bb985898": "28c84f1721b9bb1f87070f6fd802c8f7a4bbea9ae0906f873db30bd142cd4468",
    "e6ac02a8a9b8e5dff67b1d574281d39355a1cb9b8c928ad87196e5793e4e2ce5": "0460daed7dc8fac7c6024d91c611f232d475a2ffaa1d0c63958a663b35309907"
}


PRE_FILTER = 'e90be88ca1f3a8d026bbe523195ec351df08e1b0'
FILTER_STAGES = {
    "037e736fcb36100aee546f35c43b4aa3263100fe10137458b6e196b3e21acb89": "3a18a3c40ef52b254e075ba9d8826b20830a469d9c8816e61c0280b4bb985898",
    "c7410db4f4312535a94a21f51c0535f64e5fd8b839f73d7f603c4454d9b9535c": "e6ac02a8a9b8e5dff67b1d574281d39355a1cb9b8c928ad87196e5793e4e2ce5"
}


PRE_LEVEL = 'a9363da14d21e182861b4123ca8c15c18a978787'
LEVEL_STAGES = {
    "509a56be8a8d1a2684a02219f7fbdceaccea7e637cd4aa885d8ac24156c3592b": "037e736fcb36100aee546f35c43b4aa3263100fe10137458b6e196b3e21acb89",
    "6fec0b8a6538403704f609f66b5dcc295583ea696b8968aa9ebe0e7f177809ff": "c7410db4f4312535a94a21f51c0535f64e5fd8b839f73d7f603c4454d9b9535c"
}


PRE_ENDPOINT = 'd8a9aebcc944621c4ddfaf8cbcd0e0a02d7b735b'
ENDPOINT_STAGES = {
    "f82e6a30331e7b325fa5c1eb0ad5c2c7df79d7fd4c5ac829659acb80619d3e8b": "509a56be8a8d1a2684a02219f7fbdceaccea7e637cd4aa885d8ac24156c3592b",
    "6eba573c3cd9f408fe414b3da18a5216625f3d8d91b10a64466c45e0d4956320": "2e6fbab8df174969d90b3297d168cf2a906ede31370546ea675148e5120bf776",
    "3de4b32ed00e88ee136e0cc91d202a4e09d4811b543ee1ce1c252ad7bee65181": "24f33cc713fe6930aaf3953307001c43a593671cd5b4f54441e0ab4635f718b1",
    "a3cde443e8541c42cefd60b90b53ea4a10d73c644d895f5a2da1cafdaf7c3a34": "6fec0b8a6538403704f609f66b5dcc295583ea696b8968aa9ebe0e7f177809ff"
}


PRE_HARMONICS = '6187571404c318108096eedc35e2136a754f36ca'
HARMONIC_CAPTURES = {
    "2e6fbab8df174969d90b3297d168cf2a906ede31370546ea675148e5120bf776": "074958c739e901de12f9ea9e13d2e7445459d69c24afa45cb2d15dda0a1fc382",
    "24f33cc713fe6930aaf3953307001c43a593671cd5b4f54441e0ab4635f718b1": "afe1fa1d16db83dea7e419f0290a0b605475eb896c3749b5093a49acce5fd7ce"
}


PRE_RAPIDS = 'dd7be5713019713cf9244fe7367acad1ce2edf24'
RAPID_CAPTURES = {
    "074958c739e901de12f9ea9e13d2e7445459d69c24afa45cb2d15dda0a1fc382": "165d44cb47eed4b4a203ab4b0df0fed8d0f203dc550268137d5dfac830ca8432",
    "afe1fa1d16db83dea7e419f0290a0b605475eb896c3749b5093a49acce5fd7ce": "396f93ddb3e9647f4e446a3edfb09fcba48596880fd388a30cb2582d903e8c62"
}


PRE_CREEK = '10bc486a965ea1b30073b0e31d03105e1d6e059a'
CREEK_CAPTURES = {
    "4a8abd6e749a97b0af6f2244d3fb1ede9e31a7ffa4957139fae0c14526ce1a1b": "48fd28049d1878dd7794c78fe29b344afb3415413bdc3a51786203da848847c1",
    "03c2ffc1e9d7fb7809285823682c06c8f87e908d5c37185d29f8cdbb7d1de7ed": "2261866de7d1e217419334947690bc4d9d9c6030b1384a8ec39f74d3c424311e"
}


PRE_BALANCE = '158be0350304081fb9dc2882f276f080fc311d8f'
BALANCE_RESOLVES = {
    "740dccbfb373a61d1cb355bf33b69d0f4c331da03d1a6982d09142fa882d3c42": "e3893486a5b882c2e660064afa8367b564b420843d8a25ccad34bdf25d938d20",
    "e52a3a947744a03ec8b84cf37b044b95f28176f4700cb772f51a2278bc1ebc8a": "4364eb696b9707754278a42fe0c9ebdc39659c210eaf5f934deee833b407acbb",
}
PRE_WIND = 'd5bf78ee1653f9e04addf5d6d65f54f89b8fe6e8'
WIND_RESOLVES = {
    "539a71dca1c243463c33ed697efbdce2779c36eff805a58a86cc08656af5cd01": "e52a3a947744a03ec8b84cf37b044b95f28176f4700cb772f51a2278bc1ebc8a",
    "87af1750b918194d66bd479a3c60ebf329db54f2f4830b441a6a8faedf73b883": "740dccbfb373a61d1cb355bf33b69d0f4c331da03d1a6982d09142fa882d3c42",
}
PRE_SUNSET = '1b500b16ed67b4d94fb1d6e9d809d4e30c226ef0'
SUNSET_RESOLVES = {
    "92bd81d34d979d544bf37d4dec764e7843709faea3434b1d4cee13d1ff43f2e7": "87af1750b918194d66bd479a3c60ebf329db54f2f4830b441a6a8faedf73b883",
    "9503d53be3950143ccd8aa4adff3ca55788ac478f11956ba8d57ceef8cc3e228": "539a71dca1c243463c33ed697efbdce2779c36eff805a58a86cc08656af5cd01",
}
PRE_ANALYTIC = '2f9371cdcca96c2e3b9513bf77885f5a06d8eff3'
ANALYTIC_STAGES = {
    "composite1.fsh": {
        "1a8ec708cebfd7ee073d78d3ca0b97744bd6a2c15d03d29404a61be52c55ed15": "92bd81d34d979d544bf37d4dec764e7843709faea3434b1d4cee13d1ff43f2e7"
    },
    "gbuffers_water.fsh": {
        "48fd28049d1878dd7794c78fe29b344afb3415413bdc3a51786203da848847c1": "1053ae3aee0a768c37127fce9f49edcf8b50f07f314c76b14d9e969dde73194a"
    }
}


@lru_cache(maxsize=19+len(FOAM_STAGES))
def archived_fft(revision):
    data=subprocess.check_output(['git','-C',str(ROOT),'archive','--format=zip',revision,'shaders'])
    with ZipFile(BytesIO(data)) as tree:
        @lru_cache(None)
        def resolve(path):
            text=tree.read('shaders/'+path).decode('utf8').replace('\r\n','\n')
            return re.sub(r'^#include "([^"]+)"\s*$',lambda m:resolve(m[1].lstrip('/')),text,flags=re.M)
        programs = WINDOW_STAGES if revision == PRE_WINDOW else SWELL_STAGES
        return {program:resolve(program) for program in programs}


def stage_fingerprint(source,options,legacy_program=None):
    from validate import select,semantic_lines
    starting={k:'1' for k,v in options.items() if k.startswith('IRIS_FEATURE_') and v}
    if legacy_program:
        from validate_waterfall import legacy_selection
        selected,macros=legacy_selection(legacy_program,source,options,starting)
    else:
        selected,macros=select(source,options,starting)
    words=set(re.findall(r'\b\w+\b',selected))
    payload=dict(lines=semantic_lines(selected),macros={k:macros[k] for k in sorted(words) if k in macros})
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()


def diagnostic_tests():
    from validate_scene_history import legacy_scene_source
    from validate import select,routing,require,FEATURE
    from validate_settings_profiles import option_definitions,parse_properties,load_profiles
    fixture=json.loads((ROOT/'tools/fixtures/water_diagnostic_baseline.json').read_text(encoding='utf-8'))
    checked=set()
    optical_history=((PRE_EXIT_FADE,EXIT_FADE_STAGES),(PRE_POOL,POOL_STAGES),
                     (PRE_FILTER,FILTER_STAGES),(PRE_LEVEL,LEVEL_STAGES))
    balance_checked=set()
    wind_checked=set()
    sunset_checked=set()
    analytic_checked=set()
    creek_checked=set()
    edge_checked=set()
    grazing_checked=set()
    internal_checked=set()
    window_checked=set()
    optical_checked=set()
    shore_checked=set()
    currents_checked=set()
    endpoint_checked=set()
    harmonic_checked=set()
    rapids_checked=set()
    reflection_checked=set()
    slope_checked=set()
    for case in fixture['stages']:
        # This frozen resolve predates reflected sky halos. Compare its original light sources.
        options = dict(case['options'])
        if case['program'] == 'composite1.fsh':
            options['CELESTIAL_GLOW'] = 0
        elif case['program'] == 'final.fsh':
            # These display snapshots predate AA. Compare the live unfiltered path.
            options['SCENE_AA'] = 0
        name=case['program']
        source=legacy_scene_source(SHADERS/name)
        live=stage_fingerprint(source,options,legacy_program=name)
        if name=='composite1.fsh':
            previous=stage_fingerprint(archived_fft(PRE_BALANCE)[name],options,name)
            require(BALANCE_RESOLVES.get(previous,previous)==live,'Unexpected glint balance change '+str(options))
            if previous in BALANCE_RESOLVES:
                balance_checked.add(previous)
            live=previous
            previous=stage_fingerprint(archived_fft(PRE_WIND)[name],options,name)
            require(WIND_RESOLVES.get(previous,previous)==live,'Unexpected wind change '+str(options))
            if previous in WIND_RESOLVES:
                wind_checked.add(previous)
            live=previous
            previous=stage_fingerprint(archived_fft(PRE_SUNSET)[name],options,name)
            require(SUNSET_RESOLVES.get(previous,previous)==live,'Unexpected sunset change '+str(options))
            if previous in SUNSET_RESOLVES:
                sunset_checked.add(previous)
            live=previous
        if name in ANALYTIC_STAGES:
            previous=stage_fingerprint(archived_fft(PRE_ANALYTIC)[name],options,name)
            mapping=ANALYTIC_STAGES[name]
            require(mapping.get(previous,previous)==live,'Unexpected analytic wave change '+name+str(options))
            if previous in mapping:
                analytic_checked.add((name,previous))
            live=previous
        if name=='composite1.fsh':
            previous=stage_fingerprint(archived_fft(PRE_REFLECTION_EDGE)[name],options,name)
            require(REFLECTION_EDGE_STAGES.get(previous,previous)==live,
                    'Unexpected reflection edge change '+str(options))
            if previous in REFLECTION_EDGE_STAGES:
                edge_checked.add(previous)
            live=previous
        if name=='gbuffers_water.fsh':
            previous=stage_fingerprint(archived_fft(PRE_CREEK)[name],options,name)
            require(CREEK_CAPTURES.get(previous,previous)==live,'Unexpected creek capture '+str(options))
            if previous in CREEK_CAPTURES:
                creek_checked.add(previous)
            live=previous
        if name in GRAZING_STAGES:
            previous=stage_fingerprint(archived_fft(PRE_GRAZING)[name],options,name)
            mapping=GRAZING_STAGES[name]
            require(mapping.get(previous,previous)==live,'Unexpected grazing capture change '+name+str(options))
            if previous in mapping:
                grazing_checked.add((name,previous))
            live=previous
        if name=='composite1.fsh':
            previous=stage_fingerprint(archived_fft(PRE_INTERNAL)[name],options,name)
            require(INTERNAL_STAGES.get(previous,previous)==live,'Unexpected TIR change '+str(options))
            if previous in INTERNAL_STAGES:
                internal_checked.add(previous)
            live=previous
        if name in WINDOW_STAGES:
            previous=stage_fingerprint(archived_fft(PRE_WINDOW)[name],options,name)
            mapping=WINDOW_STAGES[name]
            require(mapping.get(previous,previous)==live, 'Unexpected sky window stage '+name+str(options))
            if previous in mapping:
                window_checked.add((name,previous))
            live=previous
        if name=='composite1.fsh':
            for revision, mapping in optical_history:
                previous=stage_fingerprint(archived_fft(revision)[name],options,name)
                require(mapping.get(previous,previous)==live,
                        'Unexpected optical resolve after '+revision+str(options))
                if previous in mapping:
                    optical_checked.add((revision,previous))
                live=previous
        if name=='gbuffers_water.fsh' and options.get('WATER_FLOW'):
            previous=stage_fingerprint(archived_fft(PRE_RAPIDS)[name],options,name)
            require(RAPID_CAPTURES.get(previous,previous)==live,'Unexpected steep current '+str(options))
            if previous in RAPID_CAPTURES:
                rapids_checked.add(previous)
            live=previous
            previous=stage_fingerprint(archived_fft(PRE_HARMONICS)[name],options,name)
            require(HARMONIC_CAPTURES.get(previous,previous)==live,'Unexpected current harmonic '+str(options))
            if previous in HARMONIC_CAPTURES:
                harmonic_checked.add(previous)
            live=previous
        if name in SWELL_STAGES:
            previous=stage_fingerprint(archived_fft(PRE_ENDPOINT)[name],options,name)
            require(ENDPOINT_STAGES.get(previous,previous)==live, 'Unexpected endpoint stage '+name+str(options))
            if previous in ENDPOINT_STAGES:
                endpoint_checked.add(previous)
            live=previous
            previous=stage_fingerprint(archived_fft(PRE_REFLECTION)[name],options,name)
            require(REFLECTION_STAGES.get(previous,previous)==live, 'Unexpected reflection stage '+name+str(options))
            if previous in REFLECTION_STAGES:
                reflection_checked.add(previous)
            live=previous
        if name in SWELL_STAGES:
            previous=stage_fingerprint(archived_fft(PRE_SLOPE)[name],options,name)
            require(SLOPE_STAGES.get(previous,previous)==live, 'Unexpected slope stage '+name+str(options))
            if previous in SLOPE_STAGES:
                slope_checked.add(previous)
            live=previous
        if name=='composite1.fsh' and options.get('WATER_FOAM',0) and not options.get('DEBUG_VIEW',0):
            for revision, expected in FOAM_STAGES:
                previous=stage_fingerprint(archived_fft(revision)[name],options,name)
                require(previous in expected and expected[previous]==live,
                        'Unexpected foam resolve after '+revision+str(options))
                shore_checked.add((revision,previous))
                live=previous
        if name=='gbuffers_water.fsh' and options.get('WATER_FLOW'):
            previous=stage_fingerprint(archived_fft(PRE_DIAGONAL)[name],options,name)
            if previous in DIAGONAL_CAPTURES:
                require(DIAGONAL_CAPTURES[previous]==live, 'Unexpected current capture '+str(options))
                currents_checked.add(previous)
            else:
                require(previous==live, 'Inactive current capture changed '+str(options))
            live=previous
        if name in CENTERED_STAGES and options.get('WATER_FFT') and options.get('IRIS_FEATURE_COMPUTE_SHADERS') and options.get('IRIS_FEATURE_CUSTOM_IMAGES'):
            require(live==SWELL_STAGES[name],'Swell FFT stage changed: '+name)
            centered=stage_fingerprint(archived_fft(PRE_SWELL)[name],options,name)
            require(centered==CENTERED_STAGES[name],'Centered FFT stage changed: '+name)
            checked.add(name)
            live=stage_fingerprint(archived_fft(PRE_CENTER)[name],options,name)
        require(live==case['sha256'],'Diagnostic changed normal/legacy stage '+name+str(case['options']))
    require(balance_checked==set(BALANCE_RESOLVES),'Missing glint balance signatures')
    require(wind_checked==set(WIND_RESOLVES),'Missing wind signatures')
    require(sunset_checked==set(SUNSET_RESOLVES),'Missing solar highlight signatures')
    require(analytic_checked=={(name,key) for name,table in ANALYTIC_STAGES.items() for key in table},
            'Missing analytic wave signatures')
    require(creek_checked==set(CREEK_CAPTURES),'Missing near-axis captures')
    require(edge_checked==set(REFLECTION_EDGE_STAGES),'Missing reflection edge signatures')
    require(grazing_checked=={(name,sig) for name,table in GRAZING_STAGES.items() for sig in table},
            'Incomplete grazing capture or footprint coverage')
    require(internal_checked==set(INTERNAL_STAGES),'Incomplete internal reflection origin comparison')
    require(window_checked=={(name,sig) for name,table in WINDOW_STAGES.items() for sig in table},
            'Missing historical sky window signatures')
    require(optical_checked=={(rev,sig) for rev,table in optical_history for sig in table},
            'Missing level-bed or subpixel resolve signatures')
    require(shore_checked=={(rev,sig) for rev,table in FOAM_STAGES for sig in table},
            'Missing historical foam resolve signatures')
    require(slope_checked==set(SLOPE_STAGES),'Missing slope capture or highlight signatures')
    require(rapids_checked==set(RAPID_CAPTURES),'Missing rapid captures')
    require(harmonic_checked==set(HARMONIC_CAPTURES),'Missing harmonic captures')
    require(endpoint_checked==set(ENDPOINT_STAGES),'Missing endpoint capture or resolve signatures')
    require(reflection_checked==set(REFLECTION_STAGES),'Missing reflection capture or resolve signatures')
    require(currents_checked==set(DIAGONAL_CAPTURES),'Missing diagonal current captures')
    require(checked==set(CENTERED_STAGES),'Missing centered spectral diagnostic cases')
    options=option_definitions(ROOT);defaults={k:v['default'] for k,v in options.items()}
    require(defaults['WATER_DIAGNOSTIC']=='0','Diagnostic default must be off')
    require(all('WATER_DIAGNOSTIC' not in p for p in load_profiles(ROOT).values()),'Unrequested profile override')
    checks=0;source=(SHADERS/'shaders.properties').read_text(encoding='utf-8')
    # The underwater and planar views share colortex11 but have independent
    # eligibility. The opaque-depth acceleration switch controls colortex10 only.
    window_checks=0
    for refraction,underwater,sky,rays,tiles,diagnostic in product(range(5),*((0,1),)*5):
        case={FEATURE:True,'WATER_OPTICS':1,'WATER_STYLE':1,'SCENE_COLOR_MODE':1,
              'DEBUG_VIEW':0,'WATER_DIAGNOSTIC':diagnostic,'WATER_SCREEN_REFLECTIONS':rays,
              'WATER_UNDERWATER':underwater,'SKY_STYLE':sky,'WATER_TRACE_TILES':tiles,
              'WATER_REFRACTION':refraction}
        visible=bool(underwater and sky and rays and not diagnostic)
        scheduled=bool(refraction or visible)
        values=dict(defaults,**case)
        values.pop(FEATURE)
        props=parse_properties(select(source,case,values)[0])
        require((props.get('program.composite.enabled','true')=='true')==scheduled,
                'Post-water stage scheduling differs')
        require(props.get('size.buffer.colortex11')==('0.125 0.125' if scheduled else None),
                'Unexpected post-water tile extent')
        body,macros=select(expand(SHADERS/'composite.fsh'),case)
        require(routing(body)==((11,) if scheduled else (0,)),'Shared target routing differs')
        require(('AURORA_WATER_WINDOW_ACTIVE' in macros)==visible,'Underwater window gate')
        require(('const int colortex11Format = RGBA32F;' in body)==scheduled,'Shared target storage')
        window_checks+=1
    print(f'PASS: {window_checks} shared underwater sky and planar tile schedules')
    for mode,support,hdr,debug,optics,style in product((1,2,3,5),(False,True),(0,1),(0,7),(0,1),(0,1)):
        case=dict(WATER_DIAGNOSTIC=mode,IRIS_FEATURE_PER_BUFFER_BLENDING=support,SCENE_COLOR_MODE=hdr,
                  DEBUG_VIEW=debug,WATER_OPTICS=optics,WATER_STYLE=style)
        active=bool(support and hdr and not debug)
        selected,macros=select(expand(SHADERS/'composite1.fsh'),case)
        require(('AURORA_WATER_DIAGNOSTIC_ACTIVE' in macros)==active,'Diagnostic capability gate mismatch')
        values=dict(defaults,**case);values.pop(FEATURE)
        properties=parse_properties(select(source,case,values)[0])
        require((properties.get('program.composite1.enabled','true')=='true')==active,'Diagnostic resolve scheduling differs')
        require((properties.get('blend.gbuffers_water.colortex8')=='ONE ONE ONE ONE')==active,'Diagnostic independent ownership blend missing')
        actual,_=select(expand(SHADERS/'gbuffers_water.fsh'),case)
        expected=(0,7,8) if active else ((0,7) if debug==7 else (0,))
        require(routing(actual)==expected,'Diagnostic auxiliary capture layout differs')
        if active:
            require('beginWaterDiagnostic(pixel,textureSize(colortex0,0));' in selected,'Live diagnostics not initialized')
            require('color.rgb=waterDiagnosticColor();' in selected,'Live diagnostics not displayed')
        checks+=1
    for mode in (1,2,3,4,5,6,7,8):
        case=dict(WATER_DIAGNOSTIC=mode,IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_OPTICS=1,WATER_TEMPORAL=1)
        body,macros=select(expand(SHADERS/'composite5.fsh'),case)
        require('AURORA_WATER_TEMPORAL_ACTIVE' not in macros,'Diagnostic colors leaked into temporal history')
        require(routing(body)==(0,),'Diagnostic allocates unwanted temporal output')
        require('return false;' in body,'Diagnostic bloom bypass missing')
    evidence_checks=0
    for support,optics,style,caustics,shadows,debug in product((False,True),(0,1),(0,1),(0,1),(False,True),(0,7)):
        case=dict(WATER_DIAGNOSTIC=4,IRIS_FEATURE_PER_BUFFER_BLENDING=support,WATER_OPTICS=optics,
                  WATER_STYLE=style,WATER_CAUSTICS=caustics,SHADOWS_ENABLED=shadows,DEBUG_VIEW=debug,WATER_NEARCLIP=0)
        body,macros=select(expand(SHADERS/'final.fsh'),case)
        active=bool(support and optics and style and caustics and shadows and not debug)
        require(('AURORA_WATER_NEARCLIP_EVIDENCE' in macros)==active,'Diagnostic4 existing evidence gate differs')
        require('AURORA_WATER_NEARCLIP_ACTIVE' not in macros,'Diagnostic4 enabled visible nearclip correction')
        require('AURORA_WATER_DIAGNOSTIC_ACTIVE' not in macros,'Diagnostic4 forced auxiliary capture')
        values=dict(defaults,**case);values.pop(FEATURE)
        props=parse_properties(select(source,case,values)[0])
        scheduled=bool(support and optics and style and not debug)
        require((props.get('program.composite1.enabled','true')=='true')==scheduled,'Diagnostic4 changed native scheduling')
        evidence_checks+=1
    print(f'PASS: {len(fixture["stages"])} pinned normal/legacy stage comparisons, plus {len(balance_checked)} balance resolves, {len(wind_checked)} wind resolves, {len(sunset_checked)} sunset resolves, {len(analytic_checked)} analytic stages, {len(creek_checked)} creek captures, {len(edge_checked)} reflection edge stages, {len(window_checked)} sky window stages, {len(internal_checked)} internal reflection stages, {len(grazing_checked)} grazing stages, {len(optical_checked)} optical and {len(shore_checked)} historical foam resolves, two diagonal captures, {len(rapids_checked)} rapid captures, {len(harmonic_checked)} harmonic captures, {len(endpoint_checked)} endpoint stages, {len(reflection_checked)} reflection stages, {len(slope_checked)} slope stages, two centered and two swell FFT stages, {checks} auxiliary scheduling and {evidence_checks} existing-evidence cases')
    return dict(pinned_stages=len(fixture['stages']),routing_cases=checks,evidence_cases=evidence_checks)

if __name__=='__main__':diagnostic_tests()
