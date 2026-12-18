// Which currency is used where (ISO country code -> ISO currency code).
const USED_IN = {
  EUR: "AD AT BE BG HR CY EE FI FR DE GR IE IT LV LT LU MT MC ME NL PT SM SK SI ES VA XK", USD: "US EC SV PA PR TL",
  XOF: "BJ BF CI GW ML NE SN TG", XAF: "CM CF TD CG GQ GA", AUD: "AU KI NR TV", NZD: "NZ CK NU", CHF: "CH LI", ILS: "IL PS",
  DKK: "DK FO GL", NOK: "NO", MAD: "MA EH", GBP: "GB GG IM JE", INR: "IN", AED: "AE", AFN: "AF", ALL: "AL", AMD: "AM", AOA: "AO",
  ARS: "AR", AZN: "AZ", BAM: "BA", BDT: "BD", BHD: "BH", BIF: "BI", BND: "BN", BOB: "BO", BRL: "BR", BTN: "BT", BWP: "BW", BYN: "BY",
  BZD: "BZ", CAD: "CA", CDF: "CD", CLP: "CL", CNY: "CN", COP: "CO", CRC: "CR", CUP: "CU", CZK: "CZ", DJF: "DJ", DOP: "DO", DZD: "DZ",
  EGP: "EG", ERN: "ER", ETB: "ET", FJD: "FJ", GEL: "GE", GHS: "GH", GMD: "GM", GNF: "GN", GTQ: "GT", GYD: "GY", HKD: "HK", HNL: "HN",
  HTG: "HT", HUF: "HU", IDR: "ID", IQD: "IQ", IRR: "IR", ISK: "IS", JMD: "JM", JOD: "JO", JPY: "JP", KES: "KE", KGS: "KG", KHR: "KH",
  KRW: "KR", KWD: "KW", KZT: "KZ", LAK: "LA", LBP: "LB", LKR: "LK", LRD: "LR", LSL: "LS", LYD: "LY", MDL: "MD", MGA: "MG", MKD: "MK",
  MMK: "MM", MNT: "MN", MOP: "MO", MRU: "MR", MUR: "MU", MVR: "MV", MWK: "MW", MXN: "MX", MYR: "MY", MZN: "MZ", NAD: "NA", NGN: "NG",
  NIO: "NI", NPR: "NP", OMR: "OM", PEN: "PE", PGK: "PG", PHP: "PH", PKR: "PK", PLN: "PL", PYG: "PY", QAR: "QA", RON: "RO", RSD: "RS",
  RUB: "RU", RWF: "RW", SAR: "SA", SCR: "SC", SDG: "SD", SEK: "SE", SGD: "SG", SLE: "SL", SOS: "SO", SRD: "SR", SSP: "SS", SYP: "SY",
  SZL: "SZ", THB: "TH", TJS: "TJ", TMT: "TM", TND: "TN", TRY: "TR", TTD: "TT", TWD: "TW", TZS: "TZ", UAH: "UA", UGX: "UG", UYU: "UY",
  UZS: "UZ", VES: "VE", VND: "VN", YER: "YE", ZAR: "ZA", ZMW: "ZM", ZWL: "ZW",
};
const OF = Object.fromEntries(Object.entries(USED_IN).flatMap(([cur, where]) => where.split(" ").map((c) => [c, cur])));
export const currencyOf = (country) => OF[country] ?? null;

const locale = (cur) => (cur === "INR" ? "en-IN" : undefined); // lakh and crore grouping for rupees
export const money = (x, cur, digits) => new Intl.NumberFormat(locale(cur),
  { style: "currency", currency: cur, currencyDisplay: "narrowSymbol", ...(digits == null ? {} : { minimumFractionDigits: digits, maximumFractionDigits: digits }) }).format(x);
