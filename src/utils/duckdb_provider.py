# src/utils/duckdb_provider.py
"""
DuckDB 数据提供者
用于从 DuckDB 数据库读取 A 股历史行情数据
"""

import duckdb
import pandas as pd
from datetime import datetime, timedelta
from pathlib import Path
from src.utils.config_loader import ConfigLoader


class DuckDBProvider:
    """
    DuckDB 数据源实现
    """
    
    def __init__(self, db_path=None):
        cfg = ConfigLoader.reload()
        self.db_path = db_path or cfg.get("data_provider.duckdb_path", "/home/ubuntu/data/stock_data.duckdb")
        self._conn = None
        self.last_error = ""
        
    def _get_connection(self):
        """获取数据库连接"""
        if self._conn is None:
            if not Path(self.db_path).exists():
                self.last_error = f"DuckDB 数据库文件不存在: {self.db_path}"
                return None
            self._conn = duckdb.connect(self.db_path, read_only=True)
        return self._conn
    
    def _normalize_code(self, code):
        """标准化股票代码 - 返回不带后缀的纯代码"""
        code = str(code).upper().strip()
        # 如果有后缀，去掉后缀
        if '.' in code:
            code = code.split('.')[0]
        return code
    
    def check_connectivity(self, code=None):
        """检查数据库连接"""
        conn = self._get_connection()
        if conn is None:
            return False, self.last_error
        try:
            result = conn.execute("SELECT 1").fetchone()
            return True, "ok"
        except Exception as e:
            self.last_error = str(e)
            return False, self.last_error
    
    def fetch_minute_data(self, code, start_time, end_time):
        """
        获取分钟线数据 (当前 DuckDB 只有日线数据，返回空)
        """
        # 当前数据源只有日线，分钟线返回空
        # 后续可以添加分钟线数据
        return pd.DataFrame()
    
    def fetch_kline_data(self, code, start_time, end_time, interval="1min"):
        """
        获取 K 线数据
        interval: "1min", "5min", "D" 等
        """
        if interval == "D":
            return self.fetch_daily_data(code, start_time, end_time)
        # 其他周期暂不支持
        return pd.DataFrame()
    
    def fetch_daily_data(self, code, start_time, end_time):
        """
        获取日线数据
        """
        conn = self._get_connection()
        if conn is None:
            return pd.DataFrame()
        
        try:
            code = self._normalize_code(code)
            
            # 查询日线数据
            sql = f"""
            SELECT 
                code,
                trade_date as dt,
                open,
                high,
                low,
                close,
                vol,
                amount
            FROM dat_day
            WHERE code = '{code}'
              AND trade_date >= '{start_time.strftime('%Y-%m-%d')}'
              AND trade_date <= '{end_time.strftime('%Y-%m-%d')}'
            ORDER BY trade_date ASC
            """
            
            df = conn.execute(sql).fetchdf()
            
            if df.empty:
                return pd.DataFrame()
            
            # 数据类型转换
            df['dt'] = pd.to_datetime(df['dt'])
            for col in ['open', 'high', 'low', 'close', 'vol', 'amount']:
                df[col] = pd.to_numeric(df[col], errors='coerce')
            
            df = df.dropna(subset=['dt', 'close'])
            
            return df
            
        except Exception as e:
            self.last_error = str(e)
            print(f"DuckDB 查询错误: {e}")
            return pd.DataFrame()
    
    def get_latest_bar(self, code):
        """获取最新一根 K 线"""
        conn = self._get_connection()
        if conn is None:
            return None
        
        try:
            code = self._normalize_code(code)
            
            sql = f"""
            SELECT 
                code,
                trade_date as dt,
                open,
                high,
                low,
                close,
                vol,
                amount
            FROM dat_day
            WHERE code = '{code}'
            ORDER BY trade_date DESC
            LIMIT 1
            """
            
            df = conn.execute(sql).fetchdf()
            
            if df.empty:
                return None
            
            row = df.iloc[0]
            return {
                'code': row['code'],
                'dt': row['dt'],
                'open': float(row['open']),
                'high': float(row['high']),
                'low': float(row['low']),
                'close': float(row['close']),
                'vol': float(row['vol']),
                'amount': float(row['amount'])
            }
            
        except Exception as e:
            self.last_error = str(e)
            return None
    
    def fetch_batch_data(self, codes, start_time, end_time):
        """批量获取多只股票数据"""
        results = {}
        for code in codes:
            df = self.fetch_daily_data(code, start_time, end_time)
            if not df.empty:
                results[code] = df
        return results
    
    def get_stock_list(self, industry=None, min_mv=None, max_mv=None):
        """
        获取股票列表（支持筛选）
        
        Args:
            industry: 行业筛选
            min_mv: 最小市值（亿元）
            max_mv: 最大市值（亿元）
        """
        conn = self._get_connection()
        if conn is None:
            return pd.DataFrame()
        
        try:
            # 获取最新一天的股票信息
            sql = """
            SELECT DISTINCT ON (code)
                code,
                name,
                industry,
                trade_date,
                close,
                total_mv / 1e8 as total_mv_yi,
                float_mv / 1e8 as float_mv_yi,
                pe_ttm,
                pb,
                is_st
            FROM dat_day
            WHERE trade_date = (SELECT MAX(trade_date) FROM dat_day)
            """
            
            conditions = []
            if industry:
                conditions.append(f"industry = '{industry}'")
            if min_mv:
                conditions.append(f"total_mv >= {min_mv * 1e8}")
            if max_mv:
                conditions.append(f"total_mv <= {max_mv * 1e8}")
            
            if conditions:
                sql += " AND " + " AND ".join(conditions)
            
            sql += " ORDER BY code"
            
            return conn.execute(sql).fetchdf()
            
        except Exception as e:
            self.last_error = str(e)
            return pd.DataFrame()
    
    def close(self):
        """关闭连接"""
        if self._conn:
            self._conn.close()
            self._conn = None
