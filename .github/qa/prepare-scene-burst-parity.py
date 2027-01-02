#!/usr/bin/env python3
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('mode', choices=['stock', 'candidate'])
parser.add_argument('path', type=Path)
args = parser.parse_args()
stock = args.mode == 'stock'
src = args.path.read_text()
assert 'fn burst_boundary_trace_and_measure()' not in src
assert ('fn burst_read(' in src) == stock

initial = '''
        let mut output = vec![0u8; 16 + count * 72];
        output[4..8].copy_from_slice(&((meta & 1) as u32).to_le_bytes());
        output[8..12].copy_from_slice(&(count as u32).to_le_bytes());
        output[12..16].copy_from_slice(&(((meta >> 1) & 1) as u32).to_le_bytes());
        if count > 0 {
            INITIAL_CALL
        }
        output
'''.replace('INITIAL_CALL', 'assert!(burst_read(handle, &[], &mut output[16..]));' if stock else 'assert!(burst_advance(handle, &[0; 16], &mut output));')
step = '''
        let input = [dt.to_bits(), u64::from(reduce)].map(u64::to_le_bytes).concat();
        STEP_CALL
'''.replace('STEP_CALL', '''let mut status = [0u8; 16];
        assert!(burst_advance(handle, &input, &mut status));
        let count = u32::from_le_bytes(status[8..12].try_into().unwrap()) as usize;
        let mut rows = vec![0u8; 72 * count];
        if count > 0 { assert!(burst_read(handle, &[], &mut rows)); }
        output.clear();
        output.extend_from_slice(&status);
        output.extend_from_slice(&rows);''' if stock else '''assert!(burst_advance(handle, &input, output));
        let count = u32::from_le_bytes(output[8..12].try_into().unwrap()) as usize;
        output.truncate(16 + count * 72);''')
bench_step = '''
        let input = [(1.0f64 / 60.0).to_bits(), 0].map(u64::to_le_bytes).concat();
        BENCH_CALL
'''.replace('BENCH_CALL', '''let mut status = [0u8; 16];
        assert!(burst_advance(handle, &input, &mut status));
        let count = u32::from_le_bytes(status[8..12].try_into().unwrap()) as usize;
        let mut rows = vec![0u8; 72 * count];
        if count > 0 { assert!(burst_read(handle, &[], &mut rows)); }
        std::hint::black_box((&status, &rows));
        ''' if stock else '''assert!(burst_advance(handle, &input, output));
        let count = u32::from_le_bytes(output[8..12].try_into().unwrap()) as usize;
        output.truncate(16 + count * 72);
        std::hint::black_box(&output);''')

code = '''
    fn trace_open(flags: u64, size: [f64; 2], seed: u64) -> (u64, Vec<u8>) {
        let input = [flags, size[0].to_bits(), size[1].to_bits(), seed].map(u64::to_le_bytes).concat();
        let handle = id(burst_open(0, &input)).unwrap();
        let kept = find::<KeptBurst>(handle).unwrap();
        let meta = burst_meta(&kept.lock().unwrap());
        let count = meta >> 2;
        let output = {
            __INSERT_INITIAL__
        };
        (handle, output)
    }

    fn trace_step(handle: u64, dt: f64, reduce: bool, output: &mut Vec<u8>) {
        __INSERT_STEP__
    }

    fn trace_bench_step(handle: u64, _output: &mut Vec<u8>) {
        __INSERT_BENCH__
    }

    #[test]
    fn burst_boundary_trace_and_measure() {
        use std::io::Write;
        let path = std::env::var("PARTICLE_TRACE_PATH").unwrap();
        let mut file = std::io::BufWriter::new(std::fs::File::create(path).unwrap());
        let sizes = [[720.0,480.0], [1.0,1.0], [65536.0,65536.0], [65537.0,1.0], [0.0,0.0], [f64::NAN,1.0]];
        let steps = [(0.0,false), (-0.01,false), (1.0/120.0,false), (1.0/60.0,false), (0.25,false), (f64::NAN,false), (f64::INFINITY,false), (0.1,true), (0.1,false), (0.0,false)];
        let append = |file: &mut std::io::BufWriter<std::fs::File>, output: &[u8]| {
            file.write_all(&(output.len() as u32).to_le_bytes()).unwrap();
            file.write_all(output).unwrap();
        };
        let mut n = 0;
        for flags in 0..8 {
            for size in sizes {
                for seed in [0,42,u64::MAX] {
                    let (handle, mut output) = trace_open(flags,size,seed);
                    append(&mut file,&output); n += 1;
                    for frame in 0..90 {
                        let (dt, reduce) = if frame < 60 { (1.0/60.0,false) } else { steps[(frame-60)%steps.len()] };
                        trace_step(handle,dt,reduce,&mut output);
                        append(&mut file,&output); n += 1;
                    }
                    assert!(loom_bridge::loom_bridge_free(handle));
                }
            }
        }
        file.flush().unwrap();
        println!("PARTICLE_TRACE records={n}");
        for flags in [0,1] {
            let mut timings = Vec::new();
            for round in 0..7 {
                let begin = std::time::Instant::now();
                for seed in 0..100 {
                    let (handle,mut output) = trace_open(flags,[720.0,480.0],seed);
                    for _ in 0..120 { trace_bench_step(handle,&mut output); }
                    assert!(loom_bridge::loom_bridge_free(handle));
                }
                if round > 0 { timings.push(begin.elapsed().as_nanos()); }
            }
            timings.sort_unstable();
            println!("PARTICLE_BENCH flags={flags} cases=12000 median_ns={} all_ns={timings:?}",timings[timings.len()/2]);
        }
    }
'''.replace('__INSERT_INITIAL__',initial).replace('__INSERT_STEP__',step).replace('__INSERT_BENCH__',bench_step).replace('trace_bench_step(handle: u64, _output:', 'trace_bench_step(handle: u64, output:')

# Insert inside existing tests module; do not retain in submitted source.
i = src.index('    #[test]\n    fn reaction_border_validates_inputs()')
args.path.write_text(src[:i] + code + '\n' + src[i:])
