"""Every CrossPoint screen (its Activity names, src/activities at 82ff6e63) and the walks that open them."""
import cards

SCREENS = """About BleSettings BmpViewer Boot ButtonRemap CalibreConnect ClearCache ClipSelection ClockSettings ClockSync
Confirmation Crash CrossPointWebServer DessenApp Details DictionaryDefinition DictionaryWordSelect EpubReader
EpubReaderBookmarks EpubReaderChapterSelection EpubReaderClippings EpubReaderFootnoteSelect EpubReaderMenu
EpubReaderPercentSelection FileBrowser FontDownload FrontlightPanel FullScreenMessage Home HomeButtonSettings
KOReaderAuth KOReaderSettings KOReaderSync KeyboardEntry KeyboardLayouts LanguageSelect Library NetworkModeSelection
OpdsBookBrowser OpdsServerList OpdsSettings OtaUpdate PluginCatalog PluginHubInstall QrDisplay SdFirmwareUpdate
Settings SettingsList Sleep SleepTimeoutInterval StatusBarSettings TapZonesSettings TextSettings TimezonePicker
UsbDrive WifiSelection XtcReader XtcReaderChapterSelection""".split()

SESSIONS = {
    "general": dict(steps=""">Home up confirm >SettingsList confirm >Settings
        confirm >LanguageSelect back <LanguageSelect down confirm >KeyboardLayouts back <KeyboardLayouts
        down*3 confirm >ClockSettings confirm >TimezonePicker back <TimezonePicker back <ClockSettings
        down*2 confirm >SdFirmwareUpdate >FileBrowser back <SdFirmwareUpdate down confirm >About back <About"""),
    "settings": dict(steps=""">Home up confirm >SettingsList
        down confirm >Settings up confirm >SleepTimeoutInterval back <SleepTimeoutInterval back <Settings
        down confirm >Settings confirm >TextSettings back <TextSettings up confirm >ClearCache back <ClearCache
        up confirm >StatusBarSettings back <StatusBarSettings back <Settings
        down confirm >Settings down confirm >Settings confirm >ButtonRemap"""),
    "network": dict(steps=""">Home up confirm >SettingsList up confirm >Settings
        down confirm >BleSettings back <BleSettings down confirm >KOReaderSettings confirm >KeyboardEntry back <KeyboardEntry
        back <KOReaderSettings down confirm >OpdsServerList confirm >OpdsSettings back <OpdsSettings back <OpdsServerList
        up*3 confirm >WifiSelection"""),
    # Back from the chapter list reopens the menu with no chapter loaded, and Links and Footnotes then does nothing
    # (openFootnoteSelect returns on !section), so this walk closes the menu once before it goes there.
    "reader": dict(card=cards.reader, settings={"dictionaryName": "test"}, steps=""">Home confirm >FileBrowser down confirm >EpubReader pause:6
        confirm >EpubReaderMenu confirm >EpubReaderChapterSelection back >EpubReaderMenu
        back <EpubReaderMenu pause:4 confirm >EpubReaderMenu down confirm >EpubReaderFootnoteSelect back >EpubReaderMenu down confirm <EpubReaderMenu pause:4
        confirm >EpubReaderMenu up confirm >EpubReaderBookmarks back >EpubReaderMenu
        down*7 confirm >EpubReaderPercentSelection back >EpubReaderMenu down*2 confirm >QrDisplay back >EpubReaderMenu
        up*5 confirm >ClipSelection confirm pause:1 confirm >DictionaryWordSelect >DictionaryDefinition"""),
    "clippings": dict(card=cards.reader, steps=""">Home confirm >FileBrowser down confirm >EpubReader pause:6
        confirm >EpubReaderMenu down*3 confirm >ClipSelection confirm right*3 confirm pause:4 confirm >EpubReaderMenu down
        confirm >EpubReaderClippings"""),
    "files": dict(card=cards.files, steps=""">Home down confirm >Library back >Home up confirm >FileBrowser
        confirm >XtcReader confirm >XtcReaderChapterSelection back <XtcReaderChapterSelection hold:back >FileBrowser
        down confirm >BmpViewer pause:3 confirm >Confirmation"""),
    "plugins": dict(card=cards.plugins, settings={"pluginsEnabled": 1}, steps=""">Home down*2 confirm >PluginCatalog
        down confirm >DessenApp back <DessenApp up confirm confirm >PluginHubInstall"""),
    "usb": dict(steps=""">Home up*2 confirm >CrossPointWebServer >NetworkModeSelection up confirm >UsbDrive"""),
    "calibre": dict(card=cards.wifi, wifi=True, steps=""">Home up*2 confirm >NetworkModeSelection down confirm >CalibreConnect >WifiSelection
        ~Web_server_started"""),
    "updates": dict(steps=""">Home up confirm >SettingsList confirm >Settings up*3 confirm >OtaUpdate >WifiSelection"""),
    "fonts": dict(steps=""">Home up confirm >SettingsList down*2 confirm >Settings down confirm >FontDownload >WifiSelection"""),
    # clockHasBeenSynced: otherwise joining Wi-Fi already sets the clock, before the ClockSync screen does.
    "clock": dict(card=cards.wifi, wifi=True, settings={"clockHasBeenSynced": 1}, steps=""">Home up confirm >SettingsList confirm >Settings
        up*4 confirm >ClockSettings up confirm >WifiSelection ~RTC_set_to >ClockSync"""),
    "opds": dict(card=cards.opds, wifi=True, steps=""">Home down*2 confirm ~(Atom) >OpdsBookBrowser confirm >Details
        confirm ~Downloaded ~(Atom)"""),
    "kosync": dict(card=cards.kosync, wifi=True, steps=""">Home up confirm >SettingsList up confirm >Settings down*2 confirm
        >KOReaderSettings up confirm ~Auth_response:_200 >KOReaderAuth"""),
    "kosync-book": dict(card=cards.kosync, wifi=True, settings={"longPressMenuFunction": 0}, steps=""">Home confirm >FileBrowser
        confirm >EpubReader pause:6 hold:confirm
        ~Get_progress_response:_404 >KOReaderSync confirm ~Update_progress_response:_200"""),
    "sleep": dict(steps=">Home hold:power >Sleep"),
    "no-card": dict(no_card=True, steps=">FullScreenMessage"),
    "crash": dict(crash=True, steps=">Home >Crash"),
    "touch": dict(board="x4pro", steps=""">Home tap:240,15 >FrontlightPanel tap:240,700 <FrontlightPanel
        tap:240,565 >SettingsList tap:240,380 >Settings tap:240,138 >HomeButtonSettings tap:34,62 <HomeButtonSettings
        tap:240,324 >Settings tap:240,138 >TapZonesSettings"""),
}
