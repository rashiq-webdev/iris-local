"""Small, tested synonym table for offline tool retrieval (English, Tamil script, Tanglish).

Every row is (concept, English words, Tamil-script stems, Tanglish words, probe, tool): a request that contains any
of the forms is treated as if it also said the concept, and the concept is also added to every tool description
that contains one of the English words, so "zip", "compress" and "archive" meet "ZIP archive". The probe is a
sentence the unit tests run through the retriever: the tool must rank in the top five (tests/test_tool_index.py checks
every row, and that every form maps back to its concept). Extend by adding a row WITH a probe; never add a form
without one. Tamil stems match as a prefix of a word (Tamil is suffixed: கோப்பை, கோப்புகளை), Tanglish stems of four or
more letters match as a prefix, English forms match whole words after a light stemmer.
"""

# Words that carry no routing information, in the three scripts. Tamil and Tanglish verbs of "doing" are here
# (செய், pannu): the object and the verb stem decide the tool, not the light verb.
STOPWORDS = frozenset("""
a an the to of in on at for with and or my me i you it is are was be do does did this that these those please can could
would will just all some any from into about tell as by if so we our us your there then than too very want need
let know get give take go one more also what who why how when where which something anything
ஒரு என் எனக்கு இந்த அந்த செய் செய்யவும் செய்யுங்கள் பண்ணு பண்ணுங்க பண்ண வேண்டும் உள்ள இருக்கிறது எப்படி என்ன ஐ ஆ
ah ku la oru indha intha antha andha ennoda enakku pannu pannunga panni panna irukku irukkura irukkuradhu romba nu um
ellam ella sollu enna epdi eppadi evlo evvalavu en ennai naan naanga ungal un unga ithu idhu adhu athu oru ingu inga
""".split())

# (concept, English, Tamil stems, Tanglish, probe, expected tool)
ROWS = [
    ("open", ["open", "launch"], ["திற", "ஓபன்"], ["thira", "thirakka", "oben"],
     "Chrome ஐ திற", "open_app"),
    ("close", ["close", "quit", "exit"], ["மூடு", "மூட"], ["moodu"],
     "ஜன்னலை மூடு", "window_action"),
    ("file", ["file", "files", "document", "documents"], ["கோப்ப", "ஃபைல்", "பைல்"], [],
     "ஒரு கோப்பை படி", "read_document"),
    ("folder", ["folder", "folders", "directory"], ["கோப்புறை", "கோப்பறை", "ஃபோல்டர்", "போல்டர்"], [],
     "புதிய கோப்புறை உருவாக்கு", "create_folder"),
    ("delete", ["delete", "remove", "erase", "trash", "recycle"], ["நீக்கு", "நீக்க", "அழி"],
     ["azhi", "azhikka", "alikka", "neekku"],
     "இந்த கோப்பை நீக்கு", "move_to_recycle_bin"),
    ("archive", ["zip", "compress", "archive", "bundle", "pack", "backup"], ["சுருக்கு", "ஜிப்"], ["suruku", "surukku"],
     "photos ah zip pannu", "zip_create"),
    ("extract", ["unzip", "extract", "decompress", "unpack"], ["பிரித்தெடு"], [],
     "unzip the archive", "zip_extract"),
    ("copy", ["copy"], ["நகலெடு", "நகல்"], [],
     "ஒரு கோப்பை நகலெடு", "copy_or_move"),
    ("move", ["move", "transfer"], ["நகர்த்து"], [],
     "move notes into the folder", "copy_or_move"),
    ("rename", ["rename"], ["பெயர்மாற்று"], ["peyarmatru"],
     "files ah rename pannu", "rename_path"),
    ("create", ["create", "add", "new"], ["உருவாக்கு", "உருவாக்க", "சேர்", "போடு", "வை"], ["podu", "vai", "seru", "uruvakku"],
     "oru folder uruvakku", "create_folder"),
    ("show", ["list", "show", "display", "view", "see", "contents"], ["காட்டு", "காட்ட", "காண்பி", "பட்டியல", "பார்"],
     ["kaattu", "kaatu", "kaanbi", "paaru", "paar"],
     "கோப்புகளை பட்டியலிடு", "list_folder"),
    ("search", ["search", "find", "locate", "lookup"], ["தேடு", "தேட"], ["thedu", "thedi", "theadu"],
     "இணையத்தில் தேடு", "web_search"),
    ("read", ["read"], ["படி", "படிக்க"], ["padi", "padikka"],
     "PDF ah படி", "read_document"),
    ("write", ["write", "save"], ["எழுது", "சேமி"], ["ezhuthu", "eluthu", "semi"],
     "write a report on solar panels and save it", "save_report"),
    ("send", ["send", "share", "forward"], ["அனுப்பு", "அனுப்ப"], ["anuppu", "anupu"],
     "WhatsApp la message anuppu", "android_whatsapp_draft"),
    ("phone", ["phone", "mobile", "android", "cell"], ["போன்", "கைபேசி", "தொலைபேசி", "மொபைல்"], ["phone", "mobile"],
     "என் கைபேசியின் பேட்டரி", "android_device_info"),
    ("call", ["call", "dial", "ring"], ["அழை", "அழைப்பு"], ["call"],
     "அம்மாவை அழை", "android_call"),
    ("play", ["play"], ["இயக்கு", "இயக்க", "ஒலிபரப்பு"], ["play"],
     "யூடியூபில் தமிழ் பாடல் இயக்கு", "play_on_youtube"),
    ("music", ["song", "songs", "music", "playlist", "track"], ["பாடல்", "பாட்டு", "இசை"], ["paatu", "paadal", "song"],
     "oru Tamil song play pannu", "play_on_youtube"),
    ("youtube", ["youtube"], ["யூடியூப்", "யூடியூபில்"], ["youtube"],
     "youtube la play pannu", "play_on_youtube"),
    ("volume", ["volume", "sound", "audio", "mute", "louder", "quieter", "loud"], ["ஒலி", "சத்த"],
     ["satham", "sathham", "volume"],
     "ஒலியை கூட்டு", "media_key"),
    ("raise", ["increase", "raise", "louder", "higher"], ["கூட்டு", "அதிகரி"], ["kootu", "adhigam"],
     "சத்தத்தை கூட்டு", "media_key"),
    ("lower", ["decrease", "reduce", "lower", "quieter", "down"], ["குறை", "குறைக்க"], ["kammi", "kurai", "kuraiyu"],
     "volume kammi pannu", "media_key"),
    ("reminder", ["remind", "reminder", "reminders", "alarm", "alert"], ["நினைவூட்டு", "நினைவூட்டல்", "நினைவுபடுத்து"],
     ["remind", "reminder", "ninaivoottu"],
     "நினைவூட்டல் சேர்", "add_reminder"),
    ("weather", ["weather", "forecast", "rain"], ["வானிலை", "மழை"], ["vaanilai", "mazhai"],
     "வானிலை எப்படி", "web_search"),
    ("web", ["web", "internet", "online", "google", "news"], ["இணையம்", "இணையத்தில்", "வலை"], ["internet", "web"],
     "இணையத்தில் தேடு", "web_search"),
    ("website", ["website", "webpage", "url", "link"], ["வலைத்தளம்", "இணையதளம்"], ["website"],
     "intha website ah open pannu", "open_website"),
    ("screen", ["screen", "screenshot"], ["திரை"], ["screen"],
     "திரையில் என்ன இருக்கிறது", "describe_screen"),
    ("battery", ["battery", "charge", "charging"], ["பேட்டரி", "மின்கலம்"], ["battery"],
     "பேட்டரி எவ்வளவு", "android_device_info"),
    ("lock", ["lock"], ["பூட்டு"], ["poottu"],
     "கணினியை பூட்டு", "lock_computer"),
    ("stop", ["stop", "halt", "kill", "cancel"], ["நிறுத்து", "நிறுத்த"], ["niruthu", "nirutthu"],
     "நிறுத்து the dev server", "stop_dev_process"),
    ("deploy", ["deploy", "publish", "release", "ship"], ["வெளியிடு", "வெளியிட", "பதிவேற்று"], ["deploy", "publish"],
     "site ah deploy pannu", "run_dev_command"),
    ("test", ["test", "tests", "pytest", "testing"], ["சோதனை", "சோதி"], ["test"],
     "tests run pannu", "run_dev_command"),
    ("install", ["install", "setup"], ["நிறுவு", "நிறுவ"], ["install"],
     "install the dependencies", "run_dev_command"),
    ("run", ["run", "execute"], ["ஓட்டு"], ["run"],
     "project la tests run pannu", "run_dev_command"),
    ("remember", ["remember", "note", "notes", "recall"], ["நினைவில்", "குறிப்பு"], ["remember", "note"],
     "என் குறிப்புகளை தேடு", "memory_search"),
    ("email", ["email", "mail", "e-mail"], ["மின்னஞ்சல்", "ஈமெயில்"], ["email", "mail"],
     "boss ku email draft பண்ணு", "draft_email"),
    ("message", ["message", "text", "sms", "whatsapp"], ["செய்தி", "வாட்ஸ்அப்"], ["message", "whatsapp"],
     "Ravi ku message anuppu", "android_whatsapp_draft"),
    ("gpu", ["gpu", "vram"], ["ஜிபியு"], ["gpu"],
     "ஜிபியு வெப்பநிலை என்ன", "gpu_metrics"),
    ("disk", ["disk", "storage", "drive"], ["சேமிப்பு", "டிஸ்க்"], ["disk"],
     "disk la evlo space irukku", "disk_space"),
    ("power", ["shutdown", "shut", "restart", "reboot", "poweroff"], [], ["shutdown"],
     "shut the laptop down", "schedule_power_action"),
    ("process", ["process", "processes", "slow", "lag", "sluggish", "performance"], ["மெதுவ"], ["process", "slow"],
     "laptop romba slow", "top_processes"),
]

# Extra capability words per tool (what a user may call it that its description does not say). Kept short and
# checked by tests (every name exists; every alias word is used by a probe or a dev-set prompt).
ALIASES = {
    "run_dev_command": "deploy publish release ship push git commit build compile test tests install npm pip package "
                       "dependencies pull merge branch",
    "start_dev_process": "serve server run dev watch",
    "zip_create": "compress archive bundle pack zipped backup",
    "zip_extract": "unzip decompress unpack",
    "move_to_recycle_bin": "delete remove erase trash bin",
    "open_path": "open file folder document explorer",
    "open_app": "open launch start application program",
    "describe_screen": "look see screen display analyze",
    "top_processes": "slow lag sluggish usage performance cpu memory ram hungry",
    "media_key": "volume sound mute louder quieter audio",
    "add_reminder": "remind reminder alarm alert later tomorrow",
    "web_search": "weather news price facts internet google lookup",
    "memory_search": "notes saved remember where recall",
    "search_files": "find locate files folder name extension",
    "list_folder": "list files folder contents directory everything inside",
    "draft_email": "email mail write boss",
    "android_device_info": "phone battery mobile",
    "connect_battery": "phone battery mobile",
    "gpu_metrics": "gpu temperature graphics vram",
    "disk_space": "disk storage free space drive",
    "lock_computer": "lock pc computer",
    "schedule_power_action": "shutdown shut restart reboot power off timer",
    "android_call": "call phone dial ring",
}
