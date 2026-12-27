//+------------------------------------------------------------------+
//|                                              BoomCrashAgent.mq5  |
//|  Boom/Crash spike-timing agent for MetaTrader 5                  |
//|                                                                  |
//|  Counts ticks since the last spike, estimates how many ticks are |
//|  likely left before the next one, closes the drift trade just    |
//|  before the expected spike and opens in the spike direction.     |
//|                                                                  |
//|  Spike timing is statistical. No profit is promised. Test on a   |
//|  demo account first.                                             |
//+------------------------------------------------------------------+
#property copyright "boom_crash"
#property version   "1.00"

#include <Trade\Trade.mqh>

enum ENUM_BC_MODE
  {
   BC_MONITOR=0,   // Monitor only (countdown panel)
   BC_AUTO=1,      // Full strategy (drift + spike)
   BC_SPIKE_ONLY=2 // Spike-direction entries only
  };

input ENUM_BC_MODE InpMode          = BC_AUTO;      // Mode
input double      InpLots          = 0.10;          // Lots
input int         InpStopLoss      = 0;             // Stop loss in points (0 = none)
input int         InpTakeProfit    = 0;             // Take profit in points (0 = none)
input double      InpSigma         = 6.0;           // Spike detection sigma
input int         InpSpikeTimeout  = 60;            // Spike window timeout (ticks)
input int         InpCooldown      = 20;            // Cooldown after spike (ticks)
input double      InpArmP25        = 0.35;          // Arm drift close at P(spike in 25 ticks)
input double      InpEntryP25      = 0.50;          // Open spike entry at P(spike in 25 ticks)
input double      InpDriftMinProg  = 0.15;          // Drift entry min progress (fraction of mean)
input int         InpMeanInterval  = 0;             // Mean ticks between spikes (0 = auto)
input int         InpMaxTradesDay  = 40;            // Max trades per day
input ulong       InpMagic         = 20261227;      // Magic number

//--- state
double g_deltas[];
int    g_deltaCount = 0;
double g_lastPrice  = 0.0;
int    g_tickNo     = 0;
int    g_sinceSpike = 0;
int    g_spikeCount = 0;
int    g_intervals[];
int    g_intervalCount = 0;
int    g_lastSpikeIndex = 0;
int    g_tradesToday = 0;
int    g_dayOfYear = 0;

enum Phase { PH_DRIFT, PH_ARMED, PH_SPIKE, PH_COOL };
Phase g_phase = PH_DRIFT;
int   g_spikeTicks = 0;
int   g_coolTicks = 0;
int   g_attempts = 0;

CTrade trade;

int DayOfYear();
string PhaseToString(Phase p);

//+------------------------------------------------------------------+
int OnInit()
  {
   ArrayResize(g_deltas, 250);
   ArrayResize(g_intervals, 2000);
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(20);
   g_dayOfYear = DayOfYear();
   PrintFormat("BoomCrashAgent started on %s mode=%d", _Symbol, InpMode);
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   Comment("");
  }

//+------------------------------------------------------------------+
int DayOfYear()
  {
   MqlDateTime dt;
   TimeToStruct(TimeCurrent(), dt);
   return dt.day_of_year;
  }

//+------------------------------------------------------------------+
int AutoMeanInterval()
  {
   string s = _Symbol;
   StringToUpper(s);
   if(StringFind(s, "300") >= 0)  return 300;
   if(StringFind(s, "1000") >= 0) return 1000;
   if(StringFind(s, "600") >= 0)  return 600;
   if(StringFind(s, "500") >= 0)  return 500;
   return 1000;
  }

//+------------------------------------------------------------------+
bool IsBoom()
  {
   string s = _Symbol;
   StringToUpper(s);
   if(StringFind(s, "CRASH") >= 0) return(false);
   return(StringFind(s, "BOOM") >= 0);
  }

//+------------------------------------------------------------------+
double RobustScale()
  {
   if(g_deltaCount < 10) return 0.0;
   double tmp[];
   ArrayResize(tmp, g_deltaCount);
   for(int i = 0; i < g_deltaCount; i++) tmp[i] = g_deltas[i];
   ArraySort(tmp);
   double med = tmp[g_deltaCount / 2];
   double dev[];
   ArrayResize(dev, g_deltaCount);
   for(int i = 0; i < g_deltaCount; i++) dev[i] = MathAbs(g_deltas[i] - med);
   ArraySort(dev);
   double mad = dev[g_deltaCount / 2];
   return MathMax(mad * 1.4826, 1e-12);
  }

//+------------------------------------------------------------------+
void RememberDelta(double d)
  {
   if(g_deltaCount < ArraySize(g_deltas))
     {
      g_deltas[g_deltaCount++] = d;
      return;
     }
   for(int i = 1; i < g_deltaCount; i++) g_deltas[i - 1] = g_deltas[i];
   g_deltas[g_deltaCount - 1] = d;
  }

//+------------------------------------------------------------------+
void AddInterval(int n)
  {
   if(n <= 0) return;
   if(g_intervalCount < ArraySize(g_intervals))
      g_intervals[g_intervalCount++] = n;
   else
     {
      for(int i = 1; i < g_intervalCount; i++) g_intervals[i - 1] = g_intervals[i];
      g_intervals[g_intervalCount - 1] = n;
     }
  }

//+------------------------------------------------------------------+
double ModelMean()
  {
   int meanInp = InpMeanInterval > 0 ? InpMeanInterval : AutoMeanInterval();
   if(g_intervalCount < 12) return (double)meanInp;
   double sum = 0;
   for(int i = 0; i < g_intervalCount; i++) sum += g_intervals[i];
   return sum / g_intervalCount;
  }

//+------------------------------------------------------------------+
double Survival(int n)
  {
   int meanInp = InpMeanInterval > 0 ? InpMeanInterval : AutoMeanInterval();
   if(n <= 0) return 1.0;
   if(g_intervalCount < 12)
     {
      double p = 1.0 / MathMax((double)meanInp, 1.0);
      return MathPow(1.0 - p, n);
     }
   int over = 0;
   for(int i = 0; i < g_intervalCount; i++)
      if(g_intervals[i] > n) over++;
   return (double)over / (double)g_intervalCount;
  }

//+------------------------------------------------------------------+
double ProbWithin(int survived, int k)
  {
   if(k <= 0) return 0.0;
   double s0 = Survival(survived);
   if(s0 <= 0) return 1.0;
   return 1.0 - Survival(survived + k) / s0;
  }

//+------------------------------------------------------------------+
double Quantile(double q)
  {
   int meanInp = InpMeanInterval > 0 ? InpMeanInterval : AutoMeanInterval();
   if(g_intervalCount < 12)
     {
      double p = 1.0 / MathMax((double)meanInp, 1.0);
      return MathLog(MathMax(1.0 - q, 1e-12)) / MathLog(MathMax(1.0 - p, 1e-12));
     }
   double tmp[];
   ArrayResize(tmp, g_intervalCount);
   for(int i = 0; i < g_intervalCount; i++) tmp[i] = (double)g_intervals[i];
   ArraySort(tmp);
   double pos = q * (g_intervalCount - 1);
   int lo = (int)MathFloor(pos);
   int hi = MathMin(lo + 1, g_intervalCount - 1);
   double frac = pos - lo;
   return tmp[lo] * (1 - frac) + tmp[hi] * frac;
  }

//+------------------------------------------------------------------+
double ExpectedRemaining(int survived)
  {
   if(g_intervalCount < 12) return ModelMean();
   int over = 0;
   double tail = 0;
   for(int i = 0; i < g_intervalCount; i++)
      if(g_intervals[i] > survived)
        {
         over++;
         tail += g_intervals[i] - survived;
        }
   if(over == 0) return 0.0;
   return tail / over;
  }

//+------------------------------------------------------------------+
string PhaseName(int survived)
  {
   if(survived < (int)Quantile(0.25)) return "warmup";
   if(survived < (int)Quantile(0.60)) return "normal";
   if(survived < (int)Quantile(0.85)) return "due";
   return "overdue";
  }

//+------------------------------------------------------------------+
bool SpikeReady(int survived)
  {
   if(PhaseName(survived) == "overdue") return true;
   return ProbWithin(survived, 25) >= InpEntryP25;
  }

//+------------------------------------------------------------------+
bool Hot(int survived, string &why)
  {
   string ph = PhaseName(survived);
   if(ph == "due" || ph == "overdue")
     {
      why = "phase=" + ph;
      return true;
     }
   double p25 = ProbWithin(survived, 25);
   if(p25 >= InpArmP25)
     {
      why = StringFormat("p_next_25=%.2f", p25);
      return true;
     }
   return false;
  }

//+------------------------------------------------------------------+
double PointValue()
  {
   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double tickValue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
   if(tickSize <= 0) return 0.0;
   return tickValue / tickSize;
  }

//+------------------------------------------------------------------+
int CountOwnPositions()
  {
   int n = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol
         && PositionGetInteger(POSITION_MAGIC) == (long)InpMagic)
         n++;
     }
   return n;
  }

//+------------------------------------------------------------------+
bool HasSide(const long side)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if(PositionGetInteger(POSITION_MAGIC) != (long)InpMagic) continue;
      if(PositionGetInteger(POSITION_TYPE) == side) return true;
     }
   return false;
  }

//+------------------------------------------------------------------+
void CloseAllOwn(const string reason)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if(PositionGetInteger(POSITION_MAGIC) != (long)InpMagic) continue;
      if(!trade.PositionClose(ticket))
         PrintFormat("close %I64u failed: %s (%s)", ticket, trade.ResultRetcodeDescription(), reason);
      else
         PrintFormat("closed %I64u (%s)", ticket, reason);
     }
  }

//+------------------------------------------------------------------+
void OpenSide(const ENUM_ORDER_TYPE side, const string reason)
  {
   if(g_tradesToday >= InpMaxTradesDay) return;
   if(HasSide((long)side)) return;
   if(CountOwnPositions() > 0) CloseAllOwn("flip");
   double lots = InpLots;
   double price = (side == ORDER_TYPE_BUY)
                  ? SymbolInfoDouble(_Symbol, SYMBOL_ASK)
                  : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double sl = 0, tp = 0;
   double pt = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(InpStopLoss > 0)   sl = price - (side == ORDER_TYPE_BUY ? 1 : -1) * InpStopLoss * pt;
   if(InpTakeProfit > 0) tp = price + (side == ORDER_TYPE_BUY ? 1 : -1) * InpTakeProfit * pt;
   if(!trade.PositionOpen(_Symbol, side, lots, price, sl, tp, "BC:" + reason))
     {
      PrintFormat("open failed: %s", trade.ResultRetcodeDescription());
      return;
     }
   g_tradesToday++;
   PrintFormat("opened %s lots=%.2f price=%.5f (%s)", side == ORDER_TYPE_BUY ? "BUY" : "SELL", lots, price, reason);
  }

//+------------------------------------------------------------------+
void DrawPanel(int survived)
  {
   string ph = PhaseName(survived);
   double p25 = ProbWithin(survived, 25);
   double p50 = ProbWithin(survived, 50);
   double rem = ExpectedRemaining(survived);
   string side = IsBoom() ? "BOOM (spikes UP)" : "CRASH (spikes DOWN)";
   string txt = "";
   txt += "=== BOOM/CRASH SPIKE AGENT ===\n";
   txt += side + "  mode=" + EnumToString(InpMode) + "\n";
   txt += StringFormat("ticks since spike : %d\n", survived);
   txt += StringFormat("expected ticks left: %.1f\n", rem);
   txt += StringFormat("P(spike next 25)   : %.1f%%\n", p25 * 100);
   txt += StringFormat("P(spike next 50)   : %.1f%%\n", p50 * 100);
   txt += StringFormat("phase              : %s\n", ph);
   txt += StringFormat("spikes seen        : %d   intervals learned: %d\n", g_spikeCount, g_intervalCount);
   txt += StringFormat("strategy state     : %s\n", PhaseToString(g_phase));
   txt += "NOTE: spike timing is statistical, not certain.\n";
   Comment(txt);
  }

//+------------------------------------------------------------------+
string PhaseToString(Phase p)
  {
   switch(p)
     {
      case PH_DRIFT: return "DRIFT (ride small ticks)";
      case PH_ARMED: return "ARMED (drift closed, waiting)";
      case PH_SPIKE: return "SPIKE (in spike direction)";
      case PH_COOL:  return "COOL (stand down)";
     }
   return "-";
  }

//+------------------------------------------------------------------+
void OnTick()
  {
   int day = DayOfYear();
   if(day != g_dayOfYear)
     {
      g_dayOfYear = day;
      g_tradesToday = 0;
     }

   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick)) return;
   double price = tick.last != 0 ? tick.last : tick.bid;

   g_tickNo++;
   int interval = g_sinceSpike + 1;

   if(g_lastPrice == 0.0)
     {
      g_lastPrice = price;
      DrawPanel(0);
      return;
     }

   double delta = price - g_lastPrice;
   g_lastPrice = price;
   RememberDelta(delta);

   bool spiked = false;
   if(g_deltaCount >= 10)
     {
      double thr = MathMax(InpSigma * RobustScale(), 0.0);
      if(IsBoom() && delta >= thr) spiked = true;
      if(!IsBoom() && -delta >= thr) spiked = true;
     }

   if(spiked)
     {
      g_sinceSpike = 0;
      g_spikeCount++;
      g_lastSpikeIndex = g_tickNo;
      AddInterval(interval);
      if(InpMode == BC_AUTO)
        {
         CloseAllOwn("spike fired");
         if(InpMode == BC_AUTO && g_phase == PH_SPIKE && IsBoom()) OpenSide(ORDER_TYPE_BUY, "capture spike");
         if(InpMode == BC_AUTO && g_phase == PH_SPIKE && !IsBoom()) OpenSide(ORDER_TYPE_SELL, "capture spike");
         // any spike-direction position opened earlier is closed above only if
         // it was the drift side; reopen toward the spike if we were in SPIKE
        }
      g_phase = PH_COOL;
      g_coolTicks = 0;
      g_spikeTicks = 0;
      g_attempts = 0;
      DrawPanel(0);
      return;
     }

   g_sinceSpike = interval;
   int survived = g_sinceSpike;

   if(InpMode != BC_MONITOR)
     {
      string why;
      bool hot = Hot(survived, why);

      if(g_phase == PH_COOL)
        {
         g_coolTicks++;
         if(g_coolTicks >= InpCooldown) { g_phase = PH_DRIFT; g_coolTicks = 0; }
        }
      else if(g_phase == PH_SPIKE)
        {
         g_spikeTicks++;
         if(g_spikeTicks >= InpSpikeTimeout)
           {
            CloseAllOwn("spike timeout");
            g_phase = PH_COOL;
            g_coolTicks = 0;
            g_spikeTicks = 0;
           }
        }
      else if(g_phase == PH_ARMED)
        {
         if(!hot)
           {
            CloseAllOwn("hazard eased");
            g_phase = PH_DRIFT;
            g_attempts = 0;
           }
         else if(SpikeReady(survived) && g_attempts < 1)
           {
            g_phase = PH_SPIKE;
            g_spikeTicks = 0;
            g_attempts++;
            if(InpMode == BC_AUTO)
               OpenSide(IsBoom() ? ORDER_TYPE_BUY : ORDER_TYPE_SELL, why);
           }
        }
      else // PH_DRIFT
        {
         if(hot)
           {
            if(g_attempts < 1)
              {
               CloseAllOwn("pre-spike arming");
               g_phase = PH_ARMED;
              }
           }
         else
           {
            double prog = survived / MathMax(ModelMean(), 1.0);
            if(InpMode == BC_AUTO && prog >= InpDriftMinProg)
               OpenSide(IsBoom() ? ORDER_TYPE_SELL : ORDER_TYPE_BUY, "drift");
           }
        }
     }

   DrawPanel(survived);
  }
//+------------------------------------------------------------------+
