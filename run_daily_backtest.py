#!/usr/bin/env python3
"""
日线回测入口
使用 DuckDB 数据源进行日线级别回测
"""

import sys
import os

# Add src to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from datetime import datetime, timedelta
from src.utils.config_loader import ConfigLoader
from src.utils.data_factory import DataFactory
from src.core.crown_prince import CrownPrince
from src.core.zhongshu_sheng import ZhongshuSheng
from src.core.menxia_sheng import MenxiaSheng
from src.core.shangshu_sheng import ShangshuSheng
from src.ministries.li_bu_personnel import LiBuPersonnel
from src.ministries.hu_bu_revenue import HuBuRevenue
from src.ministries.li_bu_rites import LiBuRites
from src.ministries.bing_bu_war import BingBuWar
from src.ministries.xing_bu_justice import XingBuJustice
from src.ministries.gong_bu_works import GongBuWorks
from src.strategies.strategy_factory import create_strategies


def main():
    print("=" * 60)
    print("🚀 金策智算 · 日线回测系统")
    print("=" * 60)
    
    # 加载配置
    config = ConfigLoader()
    
    # 回测参数
    initial_capital = config.get("system.initial_capital", 1000000.0)
    
    # 使用 DuckDB 数据源
    print("\n📊 初始化 DuckDB 数据源...")
    factory = DataFactory(source='duckdb')
    provider = factory.get_provider()
    
    # 检查连接
    ok, msg = provider.check_connectivity()
    if not ok:
        print(f"❌ 数据源连接失败: {msg}")
        return
    print(f"✅ 数据源连接成功")
    
    # 初始化三省六部
    print("\n🏛️ 初始化三省六部...")
    personnel = LiBuPersonnel()
    revenue = HuBuRevenue(initial_capital)
    rites = LiBuRites()
    war = BingBuWar()
    justice = XingBuJustice()
    works = GongBuWorks()
    
    prince = CrownPrince()
    chancellery = MenxiaSheng(justice)
    state_affairs = ShangshuSheng(revenue, war, justice)
    
    # 初始化策略
    print("\n📈 加载策略...")
    strategies = create_strategies()
    secretariat = ZhongshuSheng(strategies)
    
    # 注册激活策略
    active_ids = config.get("strategies.active_ids", [])
    for s in strategies:
        if not active_ids or s.id in active_ids:
            personnel.register_strategy(s)
            print(f"  ✅ 策略 {s.id} 已注册")
    
    # 回测时间范围（使用数据库中的实际数据范围）
    # 2026-01-05 到 2026-04-14
    start_date = datetime(2026, 1, 5)
    end_date = datetime(2026, 4, 14)
    
    print(f"\n📅 回测区间: {start_date.date()} ~ {end_date.date()}")
    
    # 获取股票列表 - 使用数据库中所有股票
    print("\n📋 获取股票列表...")
    
    # 从数据库获取有数据的股票
    import duckdb
    conn = duckdb.connect('/home/ubuntu/data/stock_data.duckdb', read_only=True)
    stocks = conn.execute("""
        SELECT DISTINCT code 
        FROM dat_day 
        WHERE trade_date >= '2026-01-05' 
          AND trade_date <= '2026-04-14'
          AND is_st = false
          AND close > 0
        ORDER BY code
        LIMIT 50
    """).fetchall()
    conn.close()
    
    stocks = [s[0] for s in stocks]
    print(f"  共 {len(stocks)} 只股票")
    
    # 获取市场数据
    print("\n📥 加载日线数据...")
    market_data = {}
    
    for code in stocks:
        df = provider.fetch_daily_data(code, start_date, end_date)
        if not df.empty:
            market_data[code] = df
            print(f"  ✅ {code}: {len(df)} 条")
    
    if not market_data:
        print("❌ 无有效数据，回测终止")
        return
    
    print(f"\n✅ 成功加载 {len(market_data)} 只股票数据")
    
    # 合并所有数据并按时间排序
    import pandas as pd
    combined_data = pd.concat(market_data.values())
    combined_data = combined_data.sort_values('dt').reset_index(drop=True)
    
    print(f"\n🔄 开始回测 (共 {len(combined_data)} 条K线)...")
    
    # 回测主循环
    processed = 0
    total_bars = len(combined_data)
    
    # 设置策略的回测上下文
    per_strategy_capital = initial_capital / len(strategies)
    for strategy in strategies:
        strategy.set_backtest_context(
            current_cash=per_strategy_capital,
            available_cash=per_strategy_capital,
            total_value=per_strategy_capital
        )
    
    for i, row in combined_data.iterrows():
        processed += 1
        if processed % 100 == 0:
            print(f"  处理进度: {processed}/{total_bars} ({processed*100//total_bars}%)", end='\r')
        
        kline = row.to_dict()
        
        # 更新策略的 last_price
        for strategy in strategies:
            strategy.last_price = kline.get('close', 0)
        
        # 1. 中书省：生成信号
        signals = secretariat.generate_signals(kline)
        
        for signal in signals:
            strategy_id = signal['strategy_id']
            
            # 2. 门下省：风控审核
            current_positions = state_affairs.positions.get(strategy_id, {})
            # 计算当前基金总值
            current_fund_value = revenue.cash
            for sid, positions in state_affairs.positions.items():
                for stock_code, pos in positions.items():
                    if stock_code in market_data:
                        last_price = market_data[stock_code].iloc[-1]['close']
                        current_fund_value += pos.get('qty', 0) * last_price
            
            approved, reason = chancellery.check_signal(signal, current_fund_value, current_positions, 0.0)
            
            if approved:
                # 3. 尚书省：执行
                executed = state_affairs.execute_order(strategy_id, signal, kline)
                if executed:
                    new_qty = state_affairs.positions.get(strategy_id, {}).get(kline['code'], {}).get('qty', 0)
                    secretariat.update_strategy_state(strategy_id, kline['code'], new_qty)
        
        # 检查止损止盈
        triggered_orders = state_affairs.check_stops(kline)
        for order in triggered_orders:
            executed = state_affairs.execute_order(order['strategy_id'], order, kline)
            if executed:
                secretariat.update_strategy_state(order['strategy_id'], order['code'], 0)
    
    print(f"\n\n✅ 回测完成!")
    
    # 生成报告
    print("\n" + "=" * 60)
    print("📊 回测结果报告")
    print("=" * 60)
    
    print(f"\n💰 资金状况:")
    print(f"  初始资金: {initial_capital:,.2f}")
    print(f"  当前现金: {revenue.cash:,.2f}")
    
    # 计算持仓市值
    total_position_value = 0
    if state_affairs.positions:
        print(f"\n📈 当前持仓:")
        for strategy_id, positions in state_affairs.positions.items():
            for code, pos in positions.items():
                if pos['qty'] > 0:
                    last_price = market_data.get(code, pd.DataFrame())
                    if not last_price.empty:
                        price = last_price.iloc[-1]['close']
                        value = pos['qty'] * price
                        total_position_value += value
                        print(f"  {code}: {pos['qty']}股, 市值: {value:,.2f}")
    
    total_value = revenue.cash + total_position_value
    total_pnl = total_value - initial_capital
    total_return = total_pnl / initial_capital * 100
    
    print(f"\n📊 总体业绩:")
    print(f"  总资产: {total_value:,.2f}")
    print(f"  总盈亏: {total_pnl:,.2f}")
    print(f"  总收益率: {total_return:.2f}%")
    
    # 风控统计
    print(f"\n🛡️ 风控统计:")
    print(f"  风控驳回次数: {justice.rejections}")
    print(f"  违规记录次数: {len(justice.violations)}")
    
    print("\n" + "=" * 60)


if __name__ == "__main__":
    main()
