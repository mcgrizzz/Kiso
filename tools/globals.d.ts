// Names the browser scripts use that their host page provides, for tools/check.py.

// Anki's webviews.
declare function pycmd(message: string, reply?: (value: any) => void): void;

// Tampermonkey/Violentmonkey: the userscript's @grant lines.
declare function GM_xmlhttpRequest(details: any): any;
declare function GM_getValue(key: string, fallback?: any): any;
declare function GM_setValue(key: string, value: any): void;
