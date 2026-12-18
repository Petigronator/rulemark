# Changelog

Every version is a Windows demo with a simulated market: fictional tickers, invented prices.

## 0.3.0

**New**
- **Message to yourself.** Set a price level and write why it matters to you. When the price gets
  there, your own words are on the screen, and Windows can read them aloud. Levels and messages
  stay on your PC.
- **Viewing log.** If you say yes, Rulemark counts how many times you switched to each ticker or
  came back to it, and shows the times behind every number. It only counts; it does not judge. You
  can write a rule for yourself next to the counts. The log is kept in memory and is gone when you
  close the app. Your rules and your yes or no are kept.

**Fixed**
- Version 0.2.0 wrote the tickers you viewed to its own log file on your PC
  (`%LOCALAPPDATA%\Rulemark\logs\desktop.log`). The file was never sent anywhere. Version 0.3.0 no
  longer does this, and removes the old lines the first time it starts.
- In a narrow window, the top bar no longer runs off the side.

## 0.2.0

First public build: live watchlist, candle charts, risk metrics with their calculations, ticker ID
card, English and Hebrew.
