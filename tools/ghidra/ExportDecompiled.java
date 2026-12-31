import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.listing.*;
import java.io.*;

public class ExportDecompiled extends GhidraScript {
    public void run() throws Exception {
        String[] args = getScriptArgs();
        String outDir = args.length > 0 ? args[0] : "decomp/out";
        int limit = args.length > 1 ? Integer.parseInt(args[1]) : 1000000;
        int perSec = args.length > 2 ? Integer.parseInt(args[2]) : 30;
        new File(outDir).mkdirs();
        PrintWriter w = new PrintWriter(new BufferedWriter(new FileWriter(new File(outDir, "decompiled.c"))));
        PrintWriter idx = new PrintWriter(new FileWriter(new File(outDir, "decompiled_index.tsv")));
        DecompInterface ifc = new DecompInterface();
        ifc.toggleCCode(true);
        ifc.toggleSyntaxTree(true);
        ifc.openProgram(currentProgram);
        FunctionManager fm = currentProgram.getFunctionManager();
        int n = 0, ok = 0, fail = 0;
        long t0 = System.currentTimeMillis();
        for (Function f : fm.getFunctions(true)) {
            if (f.isExternal()) continue;
            if (n >= limit) break;
            long start = System.currentTimeMillis();
            DecompileResults res = ifc.decompileFunction(f, perSec, monitor);
            boolean good = res != null && res.decompileCompleted();
            String c = good ? res.getDecompiledFunction().getC() : "// DECOMP_FAILED " + f.getName() + "\n";
            w.println("//===== " + f.getName() + " @ " + f.getEntryPoint() + " size=" + f.getBody().getNumAddresses() + " =====");
            w.println(c);
            idx.println(f.getEntryPoint() + "\t" + f.getName() + "\t" + f.getBody().getNumAddresses() + "\t" + (good ? "ok" : "fail") + "\t" + (System.currentTimeMillis() - start));
            if (good) ok++; else fail++;
            n++;
            if (n % 100 == 0) println("decompiled " + n + " ok=" + ok + " fail=" + fail + " elapsed_s=" + ((System.currentTimeMillis()-t0)/1000));
        }
        w.close(); idx.close();
        println("ExportDecompiled: total=" + n + " ok=" + ok + " fail=" + fail + " elapsed_s=" + ((System.currentTimeMillis()-t0)/1000));
    }
}
